"""Recommended observation companions, independent of any frontend."""

PAIRS={
    'warm_consumer_negative':'warm_consumer_scan',
    'deep_shadow_negative':'dense_shadow_scan', 'high_contrast_push':'dense_shadow_scan',
    'vivid_balanced_negative':'rich_color_scan', 'clear_modern_negative':'neutral_scan',
    'clean_digital_like':'clean_digital_scan', 'color_reversal_amber':'positive_transparency_warm',
    'color_reversal_soft':'positive_transparency_bright',
}

def neutral_material_scanner(contract):
    if contract['image_polarity'] == 'positive':
        return 'paper_reflection_scan' if contract['view_mode'] == 'reflective' else 'positive_transparency_scan'
    return 'neutral_scan'


def recommended_scanner(material_key,config):
    from film_foundry.core.media import developed_medium_contract
    from film_foundry.app.workflow import material_polarity_category,material_color_category
    contract = developed_medium_contract(config)
    polarity=contract['image_polarity']
    monochrome=material_color_category(config)=='monochrome'
    if contract['view_mode'] == 'reflective' and polarity == 'positive':
        return neutral_material_scanner(contract)
    if polarity!=material_polarity_category(config):
        return 'positive_transparency_scan' if polarity=='positive' else 'bw_neutral_scan' if monochrome else 'neutral_scan'
    if material_key in PAIRS:return PAIRS[material_key]
    if polarity=='positive':return 'positive_transparency_scan'
    if monochrome:return 'bw_neutral_scan'
    return 'neutral_scan'
