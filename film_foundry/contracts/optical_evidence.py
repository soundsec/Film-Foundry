"""Field-level provenance for optical coefficients, independent of their numerical use."""
from math import isclose, isfinite

from .spectral_optics import SPECTRAL_COMPONENTS


STOCK_FIELDS = {"dye_absorption_matrix", "layer_sensitivity_matrix", "film_base_density_rgb",
                "clear_support_density_rgb"}
MASK_FIELDS = {"masking_coupler.fraction", "masking_coupler.density_rgb"}
LAYER_FIELDS = {"density_rgb", "sensitivity_rgb", "spectrum"} | MASK_FIELDS
EXPOSURE_CURVES = {"exposure_sensitivity_1": 0, "exposure_sensitivity_2": 1, "exposure_sensitivity_3": 2}


def _numbers(value, depth=0):
    if isinstance(value, (list, tuple)) and 0 < len(value) <= 256 and depth < 3:
        return [_numbers(item, depth + 1) for item in value]
    if type(value) in (float, int) and isfinite(value):
        return value
    raise ValueError("Optical reference values must be finite numerical samples")


def validate_evidence(entries):
    if not isinstance(entries, (list, tuple)) or not 1 <= len(entries) <= 128:
        raise ValueError("Expected 1–128 optical evidence entries")
    result, seen = [], set()
    for entry in entries:
        if not isinstance(entry, dict) or entry.keys() - {"field", "layer", "basis", "source", "conditions", "reference_value"}:
            raise ValueError("Unknown optical evidence entry")
        name, layer, basis = entry.get("field"), entry.get("layer"), entry.get("basis")
        if not isinstance(name, str) or ("layer" in entry and (not isinstance(layer, str) or not layer.strip())):
            raise ValueError("Invalid optical evidence target")
        fields = LAYER_FIELDS if layer is not None else STOCK_FIELDS | set(SPECTRAL_COMPONENTS) | EXPOSURE_CURVES.keys()
        if name not in fields or (name, layer) in seen:
            raise ValueError("Unknown or repeated optical evidence target")
        seen.add((name, layer))
        if basis not in ("design", "documented", "measured", "inferred", "fitted"):
            raise ValueError("Unknown optical evidence basis")
        for key in ("source", "conditions"):
            required = (key == "source" and basis != "design") or (key == "conditions" and basis in ("inferred","measured","fitted"))
            if key in entry or required:
                value = entry.get(key)
                if not isinstance(value, str) or not value.strip() or len(value) > 1024:
                    raise ValueError(f"Provide optical evidence {key} for {name}")
        result.append({**entry, "reference_value": _numbers(entry.get("reference_value"))})
    return result


def _same_samples(a, b):
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same_samples(x, y) for x, y in zip(a, b))
    return isinstance(a, (float, int)) and isinstance(b, (float, int)) and isclose(a, b, rel_tol=2e-15, abs_tol=2e-16)


def evidence_report(film):
    """Compare the recorded values to this stock. Missing and edited targets retain their history."""
    layers = {row["id"]: row for row in (film.coating_stack or {}).get("layers", ())}
    profile = film.spectral_material_profile
    report = []
    for entry in validate_evidence(film.optical_evidence):
        name = entry["field"]
        if "layer" in entry:
            layer = layers.get(entry["layer"], {})
            value = (layer.get("masking_coupler", {}).get(name.split(".")[1])
                     if name in MASK_FIELDS else layer.get(name))
        elif name in STOCK_FIELDS:
            value = getattr(film, name)
        elif name in EXPOSURE_CURVES:
            exposure = film.spectral_exposure_profile
            record = EXPOSURE_CURVES[name]
            value = (list(zip(exposure.wavelengths_nm, exposure.layer_sensitivity[record]))
                     if exposure is not None and record < exposure.layer_count else None)
        elif profile is None:
            value = None
        else:
            # Keep the wavelength axis with the absorbances when comparing a spectrum.
            spectrum = profile.component_absorbance[SPECTRAL_COMPONENTS.index(name)]
            value = list(zip(profile.wavelengths_nm, spectrum))
        status = "missing" if value is None else "matches" if _same_samples(_numbers(value), entry["reference_value"]) else "changed"
        row = {**entry, "value_status": status,
               "applicable_basis": entry["basis"] if status == "matches" else "unverified"}
        if status == "changed":
            row["current_value"] = _numbers(value)
        report.append(row)
    return report
