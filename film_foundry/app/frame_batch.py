"""Per-item identity for frontends using the existing frame identity contract."""

from film_foundry.core.frame_identity import normalize_frame_identity


def frame_identity_for_item(settings, item_index, item_count):
    value = normalize_frame_identity((settings or {}).get("frame_identity"))
    if value is None:
        return None
    if item_count > 1 and "frame_id" in value:
        raise ValueError("A fixed frame_id requires a single input; use starting frame_index for a batch.")
    if "frame_index" in value:
        value["frame_index"] += item_index
    return value


def bind_stock_slot(config, identity):
    """Bind an explicitly identified exposure even when the rebate is hidden."""
    if config.film.halide_pattern is None or not identity or "frame_index" not in identity:
        return config
    from dataclasses import replace
    slot = identity["frame_index"]
    if config.film_border.strip_frame_index == slot:
        return config
    return replace(config, film_border=replace(config.film_border, strip_frame_index=slot))


def has_frame_code(border):
    plate=border.factory_composition
    if plate and plate.get("version")==2:
        return border.enabled and border.factory_marks and any(
            slot[0]=="barcode" and (slot[5]!="legacy" or len(slot)==7)
            for side in ("top","bottom") for slot in plate[side])
    return border.enabled and border.factory_marks and border.factory_barcode in {
        "code128c", "blocks", "staggered_blocks", "paired_blocks"}


def needs_strip_index(border):
    return has_frame_code(border) or (border.enabled and (border.sprocket_wear>0 or border.rebate_glow>0
                                      or bool(border.edge_optics and border.edge_optics["hole_leak"])
                                      or (border.format_key=="half_frame" and border.factory_repeat=="stock_frame")))


def numbered_border(border, index, *, actual_slot=False, patterned=False):
    from dataclasses import replace
    if patterned:
        first = border.strip_frame_index or 1
        border = replace(border, strip_frame_index=index if actual_slot else first + index - 1)
    if border.frame_number is not None:
        return replace(border, frame_number=index if actual_slot else border.frame_number + index - 1)
    if not patterned and needs_strip_index(border):
        return replace(border, strip_frame_index=index)
    return border
