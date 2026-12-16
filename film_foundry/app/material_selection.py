"""Built-in material definitions used when starting a new work."""
from dataclasses import asdict, replace
from .preset_catalog import KODACHROME_LIKE_STOCKS


VARIANTS = {
    'peel': (('dye', {'transfer': 'dye', 'donor_mode': 'residue'}),
             ('silver', {'transfer': 'silver_compound', 'donor_mode': 'silver_negative'}),
             ('soft_colour', {'transfer': 'dye', 'half_exposure': .12, 'maximum_density': 1.45,
                              'paper_reflectance': .96}),
             ('dense_silver_pair', {'transfer': 'silver_compound', 'donor_mode': 'silver_negative',
                                    'half_exposure': .16, 'maximum_density': 2.55, 'developer_capacity': 1.55}),
             ('warm_daylight', {'transfer': 'dye', 'sensitivity_ev_r': .27, 'sensitivity_ev_g': -.04, 'sensitivity_ev_b': -.13,
                                'transfer_rate_r': .95, 'transfer_rate_g': 1.05, 'transfer_rate_b': 1.06,
                                'half_exposure': .15, 'maximum_density': 1.9}),
             ('cool_shade', {'transfer': 'dye', 'sensitivity_ev_r': .15, 'sensitivity_ev_g': .03, 'sensitivity_ev_b': .16,
                             'transfer_rate_r': 1.01, 'transfer_rate_g': 1.04, 'transfer_rate_b': .93,
                             'half_exposure': .19, 'maximum_density': 2.15})),
    'integral': (('dye', {'transfer': 'dye'}), ('silver', {'transfer': 'silver_compound'}),
                 ('rich_colour', {'transfer': 'dye', 'maximum_density': 2.75, 'half_exposure': .22,
                                  'developer_capacity': 1.5}),
                 ('soft_monochrome', {'transfer': 'silver_compound', 'maximum_density': 1.35,
                                      'half_exposure': .13, 'paper_reflectance': .96}),
                 ('cream_colour', {'transfer': 'dye', 'sensitivity_ev_r': .18, 'sensitivity_ev_g': .09, 'sensitivity_ev_b': -.12,
                                   'transfer_rate_r': .90, 'transfer_rate_b': 1.14,
                                   'half_exposure': .15, 'maximum_density': 1.5, 'paper_reflectance': .97}),
                 ('cool_colour', {'transfer': 'dye', 'sensitivity_ev_r': .02, 'sensitivity_ev_g': -.07, 'sensitivity_ev_b': .29,
                                  'transfer_rate_r': 1.12, 'transfer_rate_g': 1.05, 'transfer_rate_b': .89,
                                  'half_exposure': .17, 'maximum_density': 2.35})),
    'plate': (('default', {}),
              ('mirror_polish', {'roughness': .035, 'metal_reflectance': .96, 'particle_reflectance': .79,
                                 'response_contrast': 1.95}),
              ('satin_grain', {'roughness': .25, 'metal_reflectance': .82, 'particle_reflectance': .66,
                               'response_contrast': 1.25})),
    'paper': (('variable_contrast', {'kind': 'variable_contrast'}), ('graded', {'kind': 'graded'}),
              ('direct_positive', {'kind': 'direct_positive'}), ('color', {'kind': 'color'}),
              ('warm_matte_fibre', {'kind': 'graded', 'paper_base': 'fiber', 'warmth': .82,
                                   'half_exposure': .38, 'response_contrast': 1.4, 'maximum_density': 1.8,
                                   'surface_gloss': .08, 'texture': .45}),
              ('hard_gloss_rc', {'kind': 'graded', 'paper_base': 'rc', 'warmth': 0.,
                                 'half_exposure': .46, 'response_contrast': 2.65, 'maximum_density': 2.45,
                                 'surface_gloss': .78, 'texture': .1}),
              ('matte_colour', {'kind': 'color', 'half_exposure': .35, 'response_contrast': 1.22,
                                'maximum_density': 1.5, 'surface_gloss': .10, 'texture': .31}),
              ('gloss_colour', {'kind': 'color', 'half_exposure': .43, 'response_contrast': 2.05,
                                 'maximum_density': 2.15, 'surface_gloss': .61, 'texture': .08})),
    'wet': tuple((key, {'support': key}) for key in ('glass_negative', 'ambrotype', 'tintype')),
    'cyanotype': (('default', {}),
                  ('deep_blue', {'response_contrast': 3.1, 'maximum_density': 2.9, 'half_exposure': .22,
                                 'pigment_binding': .91, 'coating_variation': .08}),
                  ('soft_brush', {'response_contrast': 1.25, 'maximum_density': 1.55, 'brush_overlap': .62,
                                  'coating_variation': .32, 'texture': .63})),
    'platinum': (('default', {}),
                 ('platinum_rich', {'platinum_fraction': .85, 'maximum_density': 2.55,
                                    'response_contrast': 1.23, 'coating_variation': .05}),
                 ('palladium_rich', {'platinum_fraction': .12, 'maximum_density': 1.85,
                                     'response_contrast': .78, 'coating_method': 'brush', 'texture': .43})),
}


VARIANT_NAMES = {
    'peel': {'dye': ('彩色撕拉片', 'Colour peel-apart'), 'silver': ('黑白正负双片', 'B&W positive / negative'),
             'soft_colour': ('柔彩撕拉片', 'Soft colour peel-apart'), 'dense_silver_pair': ('浓银正负双片', 'Dense silver positive / negative'),
             'warm_daylight': ('暖日彩色撕拉片', 'Warm daylight peel-apart'), 'cool_shade': ('冷荫彩色撕拉片', 'Cool shade peel-apart')},
    'integral': {'dye': ('彩色拍立得', 'Colour instant'), 'silver': ('黑白拍立得', 'B&W instant'),
                 'rich_colour': ('浓彩拍立得', 'Rich colour instant'), 'soft_monochrome': ('柔灰黑白拍立得', 'Soft monochrome instant'),
                 'cream_colour': ('奶油暖彩拍立得', 'Cream colour instant'), 'cool_colour': ('冷调浓彩拍立得', 'Cool colour instant')},
    'plate': {'default': ('达盖尔银版', 'Daguerreotype'), 'mirror_polish': ('镜面细抛银版', 'Mirror-polished plate'),
              'satin_grain': ('柔面细纹银版', 'Satin-grain plate')},
    'paper': {'variable_contrast': ('可变反差黑白相纸', 'Variable-contrast B&W paper'),
              'graded': ('定级黑白相纸', 'Graded B&W paper'), 'direct_positive': ('直接正像相纸', 'Direct-positive paper'),
              'color': ('彩色显色相纸', 'Chromogenic colour paper'), 'warm_matte_fibre': ('暖调哑面纤维纸', 'Warm matte fibre paper'),
              'hard_gloss_rc': ('硬调亮面 RC 相纸', 'Hard glossy RC paper'), 'matte_colour': ('柔调哑面彩纸', 'Soft matte colour paper'),
              'gloss_colour': ('浓彩亮面相纸', 'Rich glossy colour paper')},
    'wet': {'glass_negative': ('玻璃负片', 'Glass negative'), 'ambrotype': ('玻璃黑底正像', 'Ambrotype'),
            'tintype': ('深色金属正像', 'Tintype')},
    'cyanotype': {'default': ('蓝晒纸', 'Cyanotype paper'), 'deep_blue': ('深蓝高反差', 'Deep blue contrast'),
                  'soft_brush': ('柔调刷涂', 'Soft brush-coated')},
    'platinum': {'default': ('铂钯纸', 'Platinum / palladium paper'), 'platinum_rich': ('富铂中性调', 'Platinum-rich neutral'),
                 'palladium_rich': ('富钯暖调', 'Palladium-rich warm')},
}


def peel_preview_roles(material):
    roles = ('receiver', 'donor_residue')
    if material.get('transfer') == 'silver_compound' and material.get('donor_mode') == 'silver_negative':
        return (*roles, 'silver_negative')
    return roles


def recommended_film_process(config):
    """An executable standard preset, when the stock supports built-in formation."""
    from film_foundry.app import workflow
    film = config.film
    recommended = workflow.recommended_standard_develop_preset(config)
    from film_foundry.app.preset_catalog import EXTERNAL_REVERSAL_PROCESSES
    if recommended in EXTERNAL_REVERSAL_PROCESSES or recommended == 'p30_dye_bleach':
        return recommended
    if workflow.material_color_category(config) == 'color':
        composition = (film.reaction_profile or {}).get('composition', {})
        rows = [r for r in (film.coating_stack or {}).get('layers', ()) if r['kind'] == 'emulsion']
        if composition.get('incorporated_couplers') == 'absent' or (
                rows and all(r.get('coupler_fraction', 1.) == 0 for r in rows)):
            return None
    return recommended


# Presentation references for the chooser. A style family can be a design
# or a technical process. Commercial fitting targets stay in internal records.
FILM_VARIANT_TAGS = {
    **dict.fromkeys(KODACHROME_LIKE_STOCKS, 'Kodachrome-like'),
    'ilfochrome_classic': 'Ilfochrome-like',
    'tri_x_400': 'TRI-X-like',
    'foma_ortho_400': 'FOMA Ortho-like',
    'clean_digital_like': 'Digital-like',
    'high_contrast_push': 'Push-like',
    'color_reversal_soft': 'Transparency-like',
    'blue_highlight_negative': 'Split-tone-like',
    'red_rich_negative': 'Red-rich-like',
}


def variant_tag(record):
    """Public variant family used for filtering built-in materials."""
    family, key = record['family'], record['key']
    if record.get('custom_name') or record.get('origin') == 'custom':
        return ''
    if family == 'film':
        return FILM_VARIANT_TAGS.get(key, '')
    material = record.get('material', {})
    if family in ('peel', 'integral') and key not in ('dye', 'silver'):
        return 'Silver-transfer-like' if material.get('transfer') == 'silver_compound' else 'Dye-transfer-like'
    if family == 'paper' and key != material.get('kind'):
        return 'Chromogenic-paper-like' if material.get('kind') == 'color' else 'Graded-paper-like'
    if family in ('cyanotype', 'platinum', 'plate') and key != 'default':
        reference = {'cyanotype': 'Cyanotype', 'platinum': 'Platinum-palladium', 'plate': 'Daguerreotype'}
        return reference[family] + '-like'
    return ''


def material_choices(family, *, include_variants=False):
    if family == 'film':
        from film_foundry.app import workflow
        return [dict(record, family=family, origin='custom' if workflow.film_preset_path(record['key']).resolve().is_relative_to(
            workflow.USER_FILM_PRESET_DIR.resolve()) else 'builtin')
                for record in workflow.film_preset_catalog(include_variants=include_variants)]
    from film_foundry.app.material_lab_session import FAMILIES
    definition = FAMILIES[family][1]()
    return [{'family': family, 'key': key, 'material': asdict(replace(definition, **values))}
            for key, values in VARIANTS[family]]


def validate_selection(selection):
    """Resolve before replacing a workspace; never partially apply a bad choice."""
    family = selection['family']
    inverted = selection.get('invert_photo', False)
    if type(inverted) is not bool:
        raise ValueError('invert_photo must be a boolean')
    options = {'invert_photo': True} if inverted else {}
    if family == 'film':
        from film_foundry.app.workflow import film_preset_path
        from film_foundry.model.config import DarkroomConfig
        key = selection['key']
        if not key:raise ValueError('Choose a film material')
        DarkroomConfig.from_json(film_preset_path(key))
        return {'family': family, 'key': key, **options}
    from film_foundry.app.material_lab_session import FAMILIES
    definition = FAMILIES[family][1](**selection['material'])
    return {'family': family, 'material': asdict(definition), 'key': selection.get('key', 'custom'), **options}
