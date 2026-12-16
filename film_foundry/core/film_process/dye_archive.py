"""Portable inventories of identified dyes supplied by a coating or a working bath."""
import numpy as np

from .substances import DyeProduct, ProfileDye, declared_product


PREFIX = "bath_dye_pool_"


def declaration(medium):
    return medium.metadata.get("film_process_model", {}).get("bath_dye_inventory")


def describe(film, recipe, trace):
    from .coatings import emulsions
    from film_foundry.contracts.coating_stack import preloaded_dye_inventory
    ids = ([row["id"] for row in emulsions(film)] if film.ordered_coatings else
           ["Ag"] if film.effective_record_count == 1 else list("RGB"))
    stock = preloaded_dye_inventory(film.coating_stack)
    products = {key: {"density_rgb": list(rgb), "preloaded_equivalents_per_pixel_by_layer": initial,
                      "formed_by_layer": [0.] * len(ids)} for key, (rgb, initial) in stock.items()}
    for step in trace:
        key = step.get("bath_dye_product")
        if key is None:
            continue
        if key not in products:
            product = declared_product(key, recipe.coating_program["objects"]["products"][key])
            products[key] = {"density_rgb": list(product.density_rgb), "formed_by_layer": [0.] * len(ids)}
            if isinstance(product, ProfileDye):
                products[key].update(product.definition())
        amounts = products[key]["formed_by_layer"]
        for i in range(len(ids)):
            amounts[i] += step["pool_changes"][f"bath_dye_formed_layer_{i}"]
    if products:
        return {"model": "coating_dye_inventory_v2" if stock else "bath_dye_inventory_v1",
                "layer_basis": "coating" if film.ordered_coatings else "record",
                "formation_scope": "processed_frame_before_finishing", "layer_ids": ids, "products": products}


def validate_header(info):
    if not isinstance(info, dict) or info.get("model") not in ("bath_dye_inventory_v1", "coating_dye_inventory_v2") or info.get("layer_basis") not in ("coating", "record"):
        raise ValueError("Invalid bath dye inventory model")
    layers = info.get("layer_ids")
    if (not isinstance(layers, list) or not layers or any(not isinstance(k, str) or not k.strip() for k in layers)
            or len(set(layers)) != len(layers)):
        raise ValueError("Invalid bath dye layer identities")
    products = info.get("products")
    if not isinstance(products, dict) or not products:
        raise ValueError("Missing bath dye products")
    for key, spec in products.items():
        if not isinstance(spec, dict):
            raise ValueError("Invalid bath dye product")
        DyeProduct(key, spec.get("density_rgb"))
        if {"component", "wavelengths_nm", "absorbance"}.intersection(spec):
            product = declared_product(key, {k: spec[k] for k in ("component", "wavelengths_nm", "absorbance") if k in spec})
            if tuple(spec["density_rgb"]) != product.density_rgb:
                raise ValueError("Bath dye RGB anchors differ from the archived spectrum")
        amounts = spec.get("formed_by_layer")
        if not isinstance(amounts, list) or len(amounts) != len(layers) or any(
                type(v) not in (int, float) or not np.isfinite(v) or v < 0 for v in amounts):
            raise ValueError("Invalid bath dye formation totals")
        if "preloaded_equivalents_per_pixel_by_layer" in spec:
            initial = spec["preloaded_equivalents_per_pixel_by_layer"]
            if (info["model"] != "coating_dye_inventory_v2" or info["layer_basis"] != "coating"
                    or not isinstance(initial, list) or len(initial) != len(layers) or any(
                        type(v) not in (int, float) or not np.isfinite(v) or v < 0 for v in initial)):
                raise ValueError("Invalid initial coating dye inventory")


def validate_pools(info, pools, shape):
    validate_header(info)
    if pools.keys() != info["products"].keys():
        raise ValueError("Bath dye products differ from the archived inventories")
    expected = (*shape, len(info["layer_ids"]))
    for pool in pools.values():
        if pool.shape != expected or pool.dtype != np.float32 or not np.isfinite(pool).all() or np.any(pool < 0):
            raise ValueError("Invalid bath dye pool geometry or amount")
        pool.setflags(write=False)


def archive_fields(medium):
    info = declaration(medium)
    pools = getattr(medium, "bath_dyes", None)
    if info is None and pools is None:
        return {}
    if pools is None or info is None or pools.keys() != info["products"].keys():
        raise ValueError("Load the full developed medium before exporting bath dye inventories")
    return {PREFIX + key: pool for key, pool in pools.items()}


def read(data, metadata, *, load):
    from film_foundry.contracts.coating_stack import preloaded_dye_inventory
    model = metadata.get("film_process_model", {})
    info = model.get("bath_dye_inventory")
    stock = preloaded_dye_inventory(model.get("coating_stack"))
    keys = {name[len(PREFIX):] for name in data.files if name.startswith(PREFIX)}
    if info is None and not keys and not stock:
        return None
    validate_header(info)
    if stock or info["model"] == "coating_dye_inventory_v2":
        stack = model.get("coating_stack") or {}
        ids = [row["id"] for row in stack.get("layers", ()) if row["kind"] == "emulsion"]
        initial = {key: (tuple(spec["density_rgb"]), spec["preloaded_equivalents_per_pixel_by_layer"])
                   for key, spec in info["products"].items() if "preloaded_equivalents_per_pixel_by_layer" in spec}
        if not stock or stock != initial or ids != info["layer_ids"]:
            raise ValueError("Archived preloaded dyes do not match the material coating declaration")
    if keys != info["products"].keys():
        raise ValueError("Missing or undeclared bath dye arrays")
    return {key: data[PREFIX + key] for key in keys} if load else None
