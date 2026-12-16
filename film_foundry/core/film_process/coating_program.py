"""Bind physical coating exposures and bath objects to the ordinary film executor."""
from dataclasses import replace
from math import isfinite

import numpy as np

from .substances import BathCoupler, declared_product
from .silver_contact import SilverContact, SilverWorkingSolution
from .wet_exposure import bind_wet_light
from .program_model import FilmProcessAction, FilmProcessProgram, FilmProcessStep
from film_foundry.contracts.process_steps import validate_process_conditions
from film_foundry.contracts.spectral_optics import _wave
from film_foundry.contracts.spectral_exposure import _vector


def stage_conditions(step):
    row = {}
    if step.front_depth is not None:
        row["front_depth"] = step.front_depth
    if step.bath_conditions is not None:
        row["time_min"], row["temperature_c"] = step.bath_conditions
    return row


def _rgb(value):
    if (not isinstance(value, (tuple, list)) or len(value) != 3
            or any(type(v) not in (int, float) or not isfinite(v) or v < 0 for v in value)):
        raise ValueError("A printing light needs three finite nonnegative RGB doses")
    return np.asarray(value, dtype=np.float64)


def compile_coating_program(film, objects, sequence, *, key, output_polarity):
    """Return a program in physical coating order for apply_process_program."""
    if (not isinstance(objects, dict) or set(objects) != {"products", "working_baths", "lights"}
            or any(not isinstance(group, dict) for group in objects.values())):
        raise ValueError("Expected products, working baths and lights")
    if output_polarity not in ("positive", "negative"):
        raise ValueError("Expected positive or negative output polarity")
    if not isinstance(sequence, (tuple, list)) or not sequence:
        raise ValueError("Expected a nonempty sequence of bath contacts and exposures")
    products = {name: declared_product(name, spec) for name, spec in objects["products"].items()}
    baths = {}
    silver_solutions = {}
    for name, row in objects["working_baths"].items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("A working bath needs an identifier")
        options = {"nucleator_dose", "unconditioned_bleach_fraction", "condition_fraction", "silver_solution", "front_depth",
                   "active_fraction", "coupling_model"}
        if (not isinstance(row, dict) or set(row) - options not in (
                {"action"}, {"action", "product", "equivalents_per_pixel"})
                or any(row[key] is None for key in options.intersection(row))):
            raise ValueError(f"Invalid working bath definition: {name}")
        if "coupling_model" in row and "product" not in row:
            raise ValueError("A coupling model needs a working-bath dye product")
        if "silver_solution" in row:
            allowed = {"action", "silver_solution"}
            if row["action"] == "develop_color":
                allowed.update(("product", "equivalents_per_pixel"))
                if "coupling_model" in row:
                    allowed.add("coupling_model")
            if "nucleator_dose" in row:
                allowed.add("nucleator_dose")
            if row["action"] not in ("develop_silver", "develop_color") or set(row) != allowed:
                raise ValueError("Explicit development requires a silver bath or a color bath with a supplied coupler")
            try:
                silver_solutions[name] = SilverWorkingSolution(**row["silver_solution"])
            except TypeError as error:
                raise ValueError(f"Invalid silver solution coefficients in bath {name}") from error
        strength = row.get("condition_fraction", 1.)
        if "condition_fraction" in row and (row["action"] != "condition_silver"
                or type(strength) not in (float, int) or not 0 <= strength <= 1):
            raise ValueError("Silver conditioning requires a contact fraction in [0, 1]")
        if "active_fraction" in row:
            active = row["active_fraction"]
            if (row["action"] not in ("develop_silver", "develop_color", "condition_silver", "bleach_silver", "fix_halide", "silver_dye_bleach")
                    or type(active) not in (int, float) or not 0 <= active <= 1):
                raise ValueError("Invalid active fraction for this working bath")
            strength *= active
        coupler = None
        if "product" in row:
            if not isinstance(row["product"], str) or row["product"] not in products:
                raise ValueError(f"Unknown dye product in bath {name}")
            coupler = BathCoupler(products[row["product"]], row["equivalents_per_pixel"],
                                  row.get("coupling_model", "external_only"))
        baths[name] = FilmProcessStep(FilmProcessAction(row["action"]), label=name if film is None else "",
                                      strength=strength, bath_coupler=coupler, nucleator_dose=row.get("nucleator_dose"),
                                      front_depth=row.get("front_depth"),
                                      unconditioned_bleach_fraction=row.get("unconditioned_bleach_fraction"))
    lights = {}
    for name, spec in objects["lights"].items():
        if isinstance(spec, dict) and set(spec) == {"wavelength_nm", "dose"}:
            wave = spec["wavelength_nm"]
            if type(wave) not in (int, float) or not 380 <= wave <= 780:
                raise ValueError("A monochromatic printing light requires a visible wavelength")
            lights[name] = (_rgb([spec["dose"]] * 3), wave, None)
        elif isinstance(spec, dict) and set(spec) == {"wavelengths_nm", "dose_per_nm"}:
            axis = _wave(spec["wavelengths_nm"])
            if axis[0] < 380 or axis[-1] > 780:
                raise ValueError("A printing spectrum must lie within 380–780 nm")
            density = _vector(spec["dose_per_nm"], len(axis), "dose_per_nm")
            # The spectrum owns the dose. The RGB slot only identifies a printing event and its side.
            lights[name] = ((0., 0., 0.), None, (axis, density))
        else:
            lights[name] = (_rgb(spec), None, None)
    if any(not isinstance(name, str) or not name.strip() for name in lights):
        raise ValueError("A printing light needs an identifier")
    steps = []
    for row in sequence:
        if not isinstance(row, dict):
            raise ValueError("Expected an operation referencing a named bath or light")
        if (set(row) - {"conditions"} in ({"bath"}, {"bath", "silver_contact"})
                and isinstance(row["bath"], str) and row["bath"] in baths):
            name = row["bath"]
            step = baths[name]
            if "conditions" in row:
                conditions = row["conditions"]
                if (not isinstance(conditions, dict) or set(conditions) != {"time_min", "temperature_c"}
                        or any(value is None for value in conditions.values())):
                    raise ValueError("A bath contact needs its time in minutes and temperature in Celsius")
                validate_process_conditions(conditions)
                step = replace(step, bath_conditions=(conditions["time_min"], conditions["temperature_c"]))
            if name in silver_solutions or "silver_contact" in row:
                settings = row.get("silver_contact")
                if step.bath_conditions is not None and isinstance(settings, dict):
                    if "seconds" in settings:
                        raise ValueError("Specify the contact duration once in bath conditions")
                    settings = dict(settings, seconds=60. * step.bath_conditions[0])
                if (name not in silver_solutions or not isinstance(settings, dict)
                        or set(settings) - {"retained_fraction", "deposition_solver", "deposition_atol", "bath_solver"} != {"seconds", "substeps", "transport"}
                        or not isinstance(settings["transport"], str)):
                    raise ValueError(f"Bath {name} needs a silver solution and explicit contact settings")
                step = replace(step, silver_contact=SilverContact(silver_solutions[name], **settings))
            steps.append(step)
        elif set(row) == {"light", "side"} and isinstance(row["light"], str) and row["light"] in lights:
            side = row["side"]
            if side not in ("emulsion", "base"):
                raise ValueError("Unknown incident side")
            dose, wave, spectrum = lights[row["light"]]
            action = FilmProcessAction.ACTIVATE_REMAINING_HALIDE
            if film is None:
                step = FilmProcessStep(action, label=row["light"], printing_light=(tuple(map(float, dose)), side),
                                       printing_wavelength_nm=wave, printing_spectrum=spectrum)
            else:
                step = FilmProcessStep(action, wet_path=bind_wet_light(film, dose, side, wave, spectrum))
            steps.append(step)
        else:
            raise ValueError(f"Unknown or ambiguous process operation: {row}")
    return FilmProcessProgram(key, tuple(steps), output_polarity)


def recipe_program(recipe):
    declaration = recipe.coating_program
    if not isinstance(declaration, dict) or set(declaration) != {"objects", "sequence", "output_polarity"}:
        raise ValueError("A coating program needs objects, sequence and output_polarity")
    if recipe.process_steps is not None or recipe.program_key != "auto":
        raise ValueError("Select one process sequence for the working recipe")
    return compile_coating_program(None, declaration["objects"], declaration["sequence"],
                                   key="custom", output_polarity=declaration["output_polarity"])
