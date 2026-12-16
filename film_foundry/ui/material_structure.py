"""Read-only cross sections for the desktop material chooser."""
from html import escape

from film_foundry.app import workflow
from film_foundry.app.material_selection import recommended_film_process, variant_tag
from film_foundry.model.config import DarkroomConfig
from film_foundry.ui.curve_editor import text
from film_foundry.ui.i18n import tr


COLORS = {'R': '#e9b8ac', 'G': '#b8d5bc', 'B': '#b6cde3', 'filter': '#ead9a6',
          'coating': '#d2c4de', 'silver': '#c3c9d1', 'base': '#e1dfd7'}


def _film_section(record):
    config = DarkroomConfig.from_json(workflow.film_preset_path(record['key']))
    film = config.film
    preset = recommended_film_process(config)
    process = tr('preset.develop.' + preset) if preset else text('待指定外供成色工艺', 'External-coupler process required')
    layers = (film.coating_stack or {}).get('layers', ())
    title = text('乳剂结构 · 入光面起', 'Emulsion structure · front first') if layers else text('感光记录示意', 'Image records')
    rows = []
    for layer in layers:
        kind = layer['kind']
        if kind == 'emulsion':
            channel = layer['record']
            label = text('{} 记录', '{} record').format(channel)
            color = channel
        elif kind == 'filter':
            label, color = text('滤光层', 'Filter'), 'filter'
        elif kind == 'support' and 'reflectance_rgb' in layer:
            label, color = text('反射底基', 'Reflective support'), 'base'
        else:
            label, color = text('片基', 'Film support'), 'base'
        name = layer['id']
        if kind == 'emulsion' and layer.get('preloaded_dyes'):
            dyes = {'y': text('黄', 'yellow'), 'm': text('品红', 'magenta'), 'c': text('青', 'cyan')}
            label += ' · ' + text('预染', 'preloaded ') + '/'.join(dyes.get(k, k) for k in layer['preloaded_dyes'])
        if kind == 'emulsion' and name == channel + '-fast':
            name = text('高速层', 'Fast layer')
        elif kind == 'emulsion' and name == channel + '-slow':
            name = text('低速层', 'Slow layer')
        elif kind == 'filter' and name == 'yellow-filter':
            name = text('黄滤层', 'Yellow filter')
            label = ''
        if kind == 'emulsion' and name == channel:
            name = ''
        rows.append([(' · '.join(part for part in (label, name) if part), color)])
    if not layers:
        if film.color_process == 'chromogenic_monochrome':
            rows.append([(text('成色黑白乳剂', 'Chromogenic B&W emulsion'), 'coating')])
        elif workflow.material_color_category(config) == 'monochrome':
            rows.append([(text('银盐黑白乳剂', 'Silver B&W emulsion'), 'silver')])
        else:
            rows.append([(text('{} 记录', '{} record').format(channel), channel) for channel in 'RGB'])
    if not any(layer['kind'] == 'support' for layer in layers):
        rows.append([(text('片基', 'Film support'), 'base')])
    if film.halide_pattern:
        title += text(' · 银盐图案', ' · patterned silver halide')
    return process, title, rows


def _other_section(record):
    family, material = record['family'], record['material']
    if family in ('peel', 'integral'):
        silver = material['transfer'] == 'silver_compound'
        coating = text('银盐供体', 'Silver donor') if silver else text('彩色染料供体', 'Colour dye donor')
        base = text('可分离接收片', 'Separable receiver') if family == 'peel' else text('一体式接收层', 'Integral receiver')
        process = text('银扩散转移', 'Silver diffusion transfer') if silver else text('染料扩散转移', 'Dye diffusion transfer')
    elif family == 'paper':
        kind = material['kind']
        coating = text(*{'color': ('彩色成色乳剂', 'Chromogenic colour emulsion'),
                         'graded': ('定级黑白乳剂', 'Graded B&W emulsion'),
                         'variable_contrast': ('可变反差乳剂', 'Variable-contrast emulsion'),
                         'direct_positive': ('直接正像乳剂', 'Direct-positive emulsion')}[kind])
        base = text('纤维纸基', 'Fibre paper base') if material['paper_base'] == 'fiber' else text('树脂涂层纸基', 'Resin-coated paper')
        process = text('彩色相纸显影', 'Chromogenic paper development') if kind == 'color' else text('黑白相纸显影', 'B&W paper development')
    elif family == 'wet':
        coating = text('感光火棉胶层', 'Sensitized collodion')
        base = text(*{'glass_negative': ('透明玻璃', 'Clear glass'), 'ambrotype': ('深色衬底玻璃', 'Dark-backed glass'),
                      'tintype': ('深色金属板', 'Dark metal plate')}[material['support']])
        process = text('湿版火棉胶', 'Wet collodion')
    elif family == 'plate':
        coating, base = text('感光银盐表面', 'Sensitized silver surface'), text('抛光银面', 'Polished silver')
        process = text('达盖尔银版法', 'Daguerreotype')
    elif family == 'cyanotype':
        coating, base = text('铁盐感光涂层', 'Iron-salt coating'), text('纸基', 'Paper support')
        process = text('蓝晒印相', 'Cyanotype printing')
    else:
        coating, base = text('铁盐与铂钯盐涂层', 'Iron and Pt/Pd salt coating'), text('纸基', 'Paper support')
        process = text('铂钯印相', 'Platinum / palladium printing')
    return process, text('材料结构', 'Material structure'), [[(coating, 'coating')], [(base, 'base')]]


def structure_html(record):
    process, title, rows = _film_section(record) if record['family'] == 'film' else _other_section(record)
    bands = []
    for row in rows:
        cells = ''.join(f'<td colspan="{3 // len(row)}" align="center" bgcolor="{COLORS[color]}">'
                        f'<font color="#24282a">{escape(label)}</font></td>' for label, color in row)
        bands.append(f'<tr>{cells}</tr>')
    note = ''
    if record['family'] == 'film' and variant_tag(record) == 'Kodachrome-like':
        note = '<p>' + text('标定状态：尚未完成实物胶片的色彩与影调标定。',
                             'Calibration: colour and tone have yet to be calibrated against physical film.') + '</p>'
    elif variant_tag(record) in ('Ilfochrome-like', 'TRI-X-like', 'FOMA Ortho-like'):
        note = '<p>' + text('风味参考 · 尚未完成实物标定。', 'Style reference · physical calibration pending.') + '</p>'
    return (f'<b>{text("推荐工艺", "Recommended process")}</b>　{escape(process)}'
            f'<p style="margin-top:8px;margin-bottom:3px"><b>{escape(title)}</b></p>'
            '<table width="100%" cellspacing="1" cellpadding="2">' + ''.join(bands) + '</table>' + note)
