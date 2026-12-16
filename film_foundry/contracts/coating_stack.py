"""Front-to-support coating order and quantities in units of one stock record."""
from copy import deepcopy
from math import isfinite
import re

MODEL = "ordered_coatings_v1"
RECORDS = ("R", "G", "B")


def _number(value, name, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be a finite number in [{minimum}, {maximum}]")
    return float(value)


def _rgb(value, name):
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError(f"{name} requires three RGB values")
    return [_number(v, name, 0., 32.) for v in value]


def validate_non_imaging(spec):
    vectors = ("silver_density_rgb", "salt_density_rgb", "permanent_density_rgb")
    if not isinstance(spec, dict) or set(spec) - {"deposition_pore"} != {"initial_silver", *vectors}:
        raise ValueError("Non-imaging layer needs initial silver and the three optical coefficients")
    result = {"initial_silver": _number(spec["initial_silver"], "initial_silver", 0., 32.),
              **{key: _rgb(spec[key], key) for key in vectors}}
    if "deposition_pore" in spec:
        if not isinstance(spec["deposition_pore"], str) or not spec["deposition_pore"].strip():
            raise ValueError("A deposition surface needs an adjacent emulsion ID")
        result["deposition_pore"] = spec["deposition_pore"]
    return result


def validate_stack(stack):
    if stack is None:
        return None
    if not isinstance(stack, dict) or stack.get("model") != MODEL or not isinstance(stack.get("layers"), (tuple, list)):
        raise ValueError("Invalid ordered coating stack")
    if stack.keys() - {"model", "mode", "layers", "exposure_basis", "independent_grain"} or stack.get("mode", "ordered") not in ("ordered", "reduced"):
        raise ValueError("Invalid coating model or mode")
    if type(stack.get("independent_grain", False)) is not bool:
        raise ValueError("independent_grain must be true or false")
    basis = stack.get("exposure_basis", "physical")
    if basis not in ("stock", "physical"):
        raise ValueError("Unknown exposure basis for film coatings")
    rows = []
    ids = set()
    dye_absorption = {}
    for raw in stack["layers"]:
        if not isinstance(raw, dict):
            raise ValueError("Invalid coating row")
        key = raw.get("id")
        if not isinstance(key, str) or not key.strip() or key in ids:
            raise ValueError("Each coating needs a unique, non-empty ID")
        ids.add(key)
        kind = raw.get("kind")
        row = dict(id=key, kind=kind, density_rgb=_rgb(raw.get("density_rgb", [0., 0., 0.]), "density_rgb"))
        if "bleach_donor_to" in raw or "bleach_transmission" in raw:
            if basis != "physical" or stack.get("mode", "ordered") != "ordered":
                raise ValueError("Interlayer dye bleaching requires ordered physical coatings")
        if "bleach_donor_to" in raw:
            if (kind != "emulsion" and not (kind == "filter" and "non_imaging" in raw)
                    or raw["bleach_donor_to"] not in ("next", "previous")):
                raise ValueError("A silver-bearing donor must point to the next or previous emulsion")
            row["bleach_donor_to"] = raw["bleach_donor_to"]
        if "bleach_transmission" in raw:
            if kind != "filter":
                raise ValueError("Bleach transmission requires a filter or spacer layer")
            row["bleach_transmission"] = _number(raw["bleach_transmission"], "bleach_transmission", 0., 1.)
        if "non_imaging" in raw:
            spec = raw["non_imaging"]
            if kind != "filter" or basis != "physical" or not isinstance(spec, dict):
                raise ValueError("Non-imaging material requires a physical filter layer")
            row["non_imaging"] = validate_non_imaging(spec)
            amount = row["non_imaging"]["initial_silver"]
            if "density_rgb" not in raw:
                row["density_rgb"] = _rgb([p + amount*s for p,s in zip(
                    spec["permanent_density_rgb"], spec["silver_density_rgb"])], "initial density")
        if kind == "emulsion":
            record = raw.get("record")
            if record not in RECORDS:
                raise ValueError("Emulsion record must be R, G or B")
            row.update(record=record, speed_ev=_number(raw.get("speed_ev", 0.), "speed_ev", -24., 24.),
                       amount=_number(raw.get("amount", 1.), "amount", 0.0001, 32.),
                       development_rate=_number(raw.get("development_rate", 1.), "development_rate", 0., 8.),
                       coupler_fraction=_number(raw.get("coupler_fraction", 1.), "coupler_fraction", 0., 1.))
            if raw.get("sensitivity_rgb") is not None:
                row["sensitivity_rgb"] = _rgb(raw["sensitivity_rgb"], "sensitivity_rgb")
            if "iodide_mole_fraction" in raw:
                row["iodide_mole_fraction"] = _number(raw["iodide_mole_fraction"], "iodide_mole_fraction", 0., 1.)
            if "dissolution_factor" in raw:
                row["dissolution_factor"] = _number(raw["dissolution_factor"], "dissolution_factor", 0., 1.)
            if "preloaded_dyes" in raw:
                dyes = raw["preloaded_dyes"]
                if basis != "physical" or not isinstance(dyes, dict) or not dyes:
                    raise ValueError("Preloaded dyes require a physical emulsion and named dye supplies")
                row["preloaded_dyes"] = {}
                for name, supply in dyes.items():
                    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name)
                            or not isinstance(supply, dict) or set(supply) != {"equivalents_per_unit", "density_rgb"}):
                        raise ValueError("A preloaded dye needs an ID, a coating concentration and unit RGB absorption")
                    rgb = _rgb(supply["density_rgb"], "preloaded dye absorption")
                    if dye_absorption.setdefault(name, rgb) != rgb:
                        raise ValueError("Conflicting absorption for one preloaded dye")
                    concentration = _number(supply["equivalents_per_unit"], "dye equivalents per coating unit", 0., 32.)
                    row["preloaded_dyes"][name] = dict(equivalents_per_unit=concentration, density_rgb=rgb)
            if "masking_coupler" in raw:
                spec = raw["masking_coupler"]
                if basis != "physical" or not isinstance(spec, dict) or set(spec) != {"fraction", "density_rgb"}:
                    raise ValueError("A colored coupler needs a fraction and unit RGB density on a physical emulsion")
                fraction = _number(spec["fraction"], "colored coupler fraction", 0., 1.)
                rgb = _rgb(spec["density_rgb"], "colored coupler density")
                if not fraction or not any(rgb) or not row["coupler_fraction"]:
                    raise ValueError("A colored coupler needs a positive inventory and absorption")
                row["masking_coupler"] = {"fraction": fraction, "density_rgb": rgb}
            if "band_nm" in raw:
                band = raw["band_nm"]
                if (not isinstance(band, (list, tuple)) or len(band) != 2 or
                    any(type(n) is not int or not 380 <= n <= 780 or n % 5 for n in band) or band[0] >= band[1]):
                    raise ValueError("Use a visible band from 380 to 780 nm in 5 nm steps")
                if basis != "physical" or "sensitivity_rgb" in row:
                    raise ValueError("A wavelength band requires physical optics and replaces RGB sensitivity")
                row["band_nm"] = list(band)
        elif kind == "support":
            if basis != "physical" or any(row["density_rgb"]) or any(r["kind"] == "support" for r in rows):
                raise ValueError("Place one stock support in the physical path; its density comes from the material")
            if "reflectance_rgb" in raw:
                rgb = _rgb(raw["reflectance_rgb"], "support reflectance")
                if max(rgb) > 1.:
                    raise ValueError("Support reflectance must be between zero and one")
                row["reflectance_rgb"] = rgb
        elif kind != "filter":
            raise ValueError("Unknown coating kind")
        if "spectrum" in raw:
            if kind == "support" or basis != "physical" or "band_nm" in row:
                raise ValueError("A coating spectrum needs physical optics and replaces the passband")
            row["spectrum"] = validate_curve(raw["spectrum"])
        if "rear_return_absorber" in raw:
            if type(raw["rear_return_absorber"]) is not bool or kind != "filter":
                raise ValueError("rear_return_absorber is a boolean filter property")
            if raw["rear_return_absorber"]:
                if basis != "physical" or len(set(row["density_rgb"])) != 1 or "spectrum" in row:
                    raise ValueError("The scalar rear-return path requires a neutral RGB filter in a physical stack")
            row["rear_return_absorber"] = raw["rear_return_absorber"]
        unknown = raw.keys() - row.keys()
        if unknown:
            raise ValueError(f"Unknown coating fields: {sorted(unknown)}")
        rows.append(row)
    if not any(row["kind"] == "emulsion" for row in rows):
        raise ValueError("The stack needs at least one photosensitive coating")
    last_receptor = max(i for i, row in enumerate(rows) if row["kind"] == "emulsion")
    if any("reflectance_rgb" in row for row in rows[:-1]):
        raise ValueError("The opaque reflector must terminate the coating stack")
    if any(row.get("rear_return_absorber") for row in rows[:last_receptor]):
        raise ValueError("Place rear-return filters behind all photosensitive coatings")
    result = dict(model=MODEL, layers=rows)
    for pos, row in enumerate(rows):
        pore = row.get("non_imaging", {}).get("deposition_pore")
        if pore is not None and (stack.get("mode", "ordered") != "ordered" or not any(
                rows[i]["kind"] == "emulsion" and rows[i]["id"] == pore
                for i in (pos-1, pos+1) if 0 <= i < len(rows))):
            raise ValueError("A deposition pore must belong to an immediately adjacent ordered emulsion")
    if any("dissolution_factor" in row for row in rows) and (basis != "physical" or stack.get("mode", "ordered") != "ordered"):
        raise ValueError("Layer dissolution requires ordered physical emulsions")
    bleach_transfer_paths(result)
    if "mode" in stack:
        result["mode"] = stack["mode"]
    if stack.get("independent_grain"):
        result["independent_grain"] = True
    if basis == "stock":
        result["exposure_basis"] = basis
    return result


def validate_curve(points):
    if not isinstance(points, (list, tuple)) or not 2 <= len(points) <= 81:
        raise ValueError("Use 2–81 wavelength points")
    curve = []
    for pair in points:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("Each spectral point needs a wavelength and a fraction")
        nm = _number(pair[0], "wavelength", 380, 780)
        if curve and nm <= curve[-1][0]:
            raise ValueError("Wavelengths must increase")
        curve.append([nm, _number(pair[1], "response / transmission", 0, 1)])
    if curve[0][0] != 380 or curve[-1][0] != 780:
        raise ValueError("Include the 380 nm and 780 nm endpoints")
    return curve


def bleach_transfer_paths(stack):
    """Directed contact with the nearest emulsion. Unspecified spacers break direct contact."""
    layers = (stack or {}).get("layers", ())
    if not any("bleach_donor_to" in row for row in layers):
        return ()
    emulsion = {}
    passive = {}
    for pos, row in enumerate(layers):
        if row["kind"] == "emulsion":
            emulsion[pos] = len(emulsion)
        elif "non_imaging" in row:
            passive[pos] = len(passive)
    paths = []
    for pos, row in enumerate(layers):
        direction = row.get("bleach_donor_to")
        if direction is None:
            continue
        stride = 1 if direction == "next" else -1
        transmission = 1.
        for target in range(pos + stride, len(layers) if stride > 0 else -1, stride):
            if target in emulsion:
                break
            spacer = layers[target]
            if spacer["kind"] == "support":
                raise ValueError("An interlayer bleach contact cannot cross the support")
            transmission *= spacer.get("bleach_transmission", 0.)
        else:
            raise ValueError("Bleach donor has no receiving emulsion on the selected side")
        is_passive = pos in passive
        donor = passive[pos] if is_passive else emulsion[pos]
        paths.append((is_passive, donor, emulsion[target], transmission))
    return paths


def has_layer_separation(stack, *, silver_only=False):
    """Inspect validated rows, independent of the selected execution mode."""
    if not stack:
        return False
    layers = stack["layers"]
    if support_reflectance(stack) is not None:
        return True
    if has_masking_couplers(stack) or any("non_imaging" in row or "preloaded_dyes" in row or "bleach_donor_to" in row or "dissolution_factor" in row for row in layers):
        return True
    if any(row["kind"] == "filter" and (any(row.get("density_rgb", ())) or
           any(v < 1 for _, v in row.get("spectrum", ()))) for row in layers):
        return True
    receptors = [row for row in layers if row["kind"] == "emulsion"]
    if len(receptors) < 2:
        return False
    if any(row["kind"] == "support" for row in layers):
        position = next(i for i, row in enumerate(layers) if row["kind"] == "support")
        if any(r["kind"] == "emulsion" for r in layers[:position]) and any(r["kind"] == "emulsion" for r in layers[position+1:]):
            return True
    if any(any(row.get("density_rgb", ())) for row in receptors):
        return True
    responses = {(row.get("iodide_mole_fraction"), row.get("speed_ev", 0.), row.get("development_rate", 1.), None if silver_only else row.get("coupler_fraction", 1.),
                  tuple(row.get("sensitivity_rgb", ())), tuple(row.get("band_nm", ())),
                  tuple(map(tuple, row.get("spectrum", ())))) for row in receptors}
    return len(responses) > 1


def support_reflectance(stack):
    if stack and stack["layers"]:
        return stack["layers"][-1].get("reflectance_rgb")
    return None


def has_masking_couplers(stack):
    return bool(stack and any("masking_coupler" in row for row in stack["layers"]))


def preloaded_dye_inventory(stack):
    """Unit absorption and initial equivalents per pixel in physical emulsion order."""
    rows = [row for row in (stack or {}).get("layers", ()) if row["kind"] == "emulsion"]
    inventory = {}
    for i, row in enumerate(rows):
        for key, supply in row.get("preloaded_dyes", {}).items():
            if key not in inventory:
                inventory[key] = (tuple(supply["density_rgb"]), [0.] * len(rows))
            inventory[key][1][i] = row.get("amount", 1.) * supply["equivalents_per_unit"]
    return inventory


def split_emulsion(layers, index):
    """Bisect one physical coating, retaining its ID on the first half."""
    row = layers[index]
    if row["kind"] != "emulsion" or row["amount"] < .0002:
        raise ValueError("Select an emulsion with enough coating material to divide")
    half = deepcopy(row)
    half["amount"] *= .5
    half["density_rgb"] = [d*.5 for d in row["density_rgb"]]
    other = deepcopy(half)
    used = {r["id"] for r in layers}
    serial = 2
    while f'{row["id"]}-{serial}' in used:
        serial += 1
    other["id"] = f'{row["id"]}-{serial}'
    return half, other


def example_stack(monochrome=False):
    layers = []
    for record in (("G",) if monochrome else ("B", "G", "R")):
        for name, ev, amount in (("fast", .8, .4), ("slow", -.55, .6)):
            label = "Ag" if monochrome else record
            layers.append(dict(id=f"{label}-{name}", kind="emulsion", record=record,
                               speed_ev=ev, amount=amount, density_rgb=[.025, .025, .04]))
        if record == "B":
            layers.append(dict(id="yellow-filter", kind="filter", density_rgb=[.015, .025, .85]))
    return validate_stack(dict(model=MODEL, layers=layers))
