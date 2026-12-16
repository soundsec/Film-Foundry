"""Media-family helpers.

The current engine is implemented for electronic negatives, but the public
configuration needs room for slide film, instant materials, direct-positive
paper, and historic plates.  Keep these checks centralized so future branches
do not scatter string comparisons through the engine.
"""

from __future__ import annotations

from film_foundry.model.config import DarkroomConfig
from .base_optics import base_type as chromogenic_base_type


NEGATIVE_PROCESSES = {"negative", "color_negative", "bw_negative", "film_negative"}
POSITIVE_PROCESSES = {"positive", "slide", "reversal", "direct_positive", "instant", "daguerreotype"}
NEGATIVE_TRANSPARENCY_INTERPRETERS = ("negative_scan",)
POSITIVE_TRANSPARENCY_INTERPRETERS = ("positive_transparency_scan",)
REFLECTIVE_INTERPRETERS = ("reflective_scan",)
PLATE_INTERPRETERS = ("plate_view",)


def reflection_only(view_mode, base_type):
    """Support and viewing contract determine the light path independently of polarity."""
    return (view_mode in ("reflective", "angle_reflective")
            or base_type in ("opaque_reflecting_support", "paper_base", "metal_plate"))


def stock_reflection_only(film):
    from film_foundry.contracts.coating_stack import support_reflectance
    return (support_reflectance(film.coating_stack) is not None or
            normalized_process(film.medium_process) in ("instant", "direct_positive", "daguerreotype"))


def capture_geometry(requested, *, opaque):
    if requested not in ("auto", "transmission", "reflection"):
        raise ValueError("Unknown scan capture geometry")
    if opaque and requested == "transmission":
        raise ValueError("不透明介质需要反射扫描 / Opaque media require reflection scanning")
    return "reflection" if opaque or requested == "reflection" else "transmission"


def normalized_process(value: str | None) -> str:
    return str(value or "negative").strip().lower().replace("-", "_").replace(" ", "_")


def config_medium_process(config: DarkroomConfig) -> str:
    """Return the material's declared/native process identity."""
    film_process = normalized_process(getattr(config.film, "medium_process", ""))
    if film_process:
        return film_process
    return normalized_process(getattr(config, "medium", "film_negative"))


def config_development_process(config: DarkroomConfig) -> str:
    """Return the process-program result used for development dispatch.

    Explicit reduced film programs are authoritative.  ``auto`` preserves old
    preset behavior, except that a legacy develop preset explicitly declaring
    reversal/slide may still route a negative material through reversal.
    """
    if config.chemistry.coating_program is not None or getattr(config.chemistry, "process_steps", None) is not None:
        from film_foundry.core.film_process.recipe import program_from_develop_recipe
        from film_foundry.core.implementation_plan import resolve_implementation_plan
        plan=resolve_implementation_plan(config)
        if plan.basic_formation_only:
            from film_foundry.core.basic_formation import basic_formation_config
            config,_=basic_formation_config(config)
        return "reversal" if program_from_develop_recipe(config.chemistry,coupled_intervals=plan.coupled_intervals).output_polarity == "positive" else "negative"
    program_key = normalized_process(getattr(config.chemistry, "program_key", "auto"))
    if program_key in {"bw_reversal", "color_reversal"}:
        return "reversal"
    if program_key in {
        "bw_negative",
        "color_negative",
        "color_negative_bleach_bypass",
    }:
        return "negative"
    recipe_process = normalized_process(getattr(config.chemistry, "medium_process", ""))
    if recipe_process in {"slide", "reversal", "positive"}:
        return recipe_process
    return config_medium_process(config)


def is_negative_process(config: DarkroomConfig) -> bool:
    process = config_medium_process(config)
    return process in NEGATIVE_PROCESSES or process.endswith("_negative")


def is_positive_process(config: DarkroomConfig) -> bool:
    return config_medium_process(config) in POSITIVE_PROCESSES


def is_monochrome_process(config: DarkroomConfig) -> bool:
    """Return whether the selected program produces a monochrome silver image."""
    if config.chemistry.coating_program is not None:
        from .film_process.recipe import resolve_program_key
        return resolve_program_key(config.chemistry).startswith("bw_")
    if getattr(config.chemistry, "process_steps", None) is not None:
        from film_foundry.contracts.process_steps import validate_process_steps
        return is_monochrome_material(config) or not any(step["action"] == "develop_color" for step in validate_process_steps(config.chemistry.process_steps))
    mode = normalized_process(getattr(config, "mode", ""))
    program = normalized_process(getattr(config.chemistry, "program_key", "auto"))
    color_process = normalized_process(getattr(config.film, "color_process", ""))
    return (
        program in {"bw_negative", "bw_reversal"}
        or mode in {"bw_negative", "bw_positive", "monochrome"}
        or color_process in {"bw", "black_white", "monochrome"}
    )


def is_monochrome_material(config: DarkroomConfig) -> bool:
    """Return material identity without inferring it from the process program."""
    color_process = normalized_process(getattr(config.film, "color_process", ""))
    return color_process in {"bw", "black_white", "monochrome"}


def developed_medium_contract(config: DarkroomConfig, *, process_trace=()) -> dict[str, object]:
    from film_foundry.contracts.coating_stack import support_reflectance
    contract = nominal_medium_contract(config)
    if support_reflectance(config.film.coating_stack) is not None:
        contract.update(view_mode="reflective", base_type="opaque_reflecting_support")
        if contract["image_polarity"] == "positive":
            contract["compatible_interpreters"] = REFLECTIVE_INTERPRETERS
    if config.chemistry.process_steps is None and config.chemistry.coating_program is None:
        return contract
    from .film_process.polarity import material_response_polarity
    assessment = material_response_polarity(config, process_trace)
    response = assessment["response"]
    polarity = response if response in ("positive", "negative") else "undetermined"
    interpreters = {"positive": REFLECTIVE_INTERPRETERS if contract["view_mode"] == "reflective" else POSITIVE_TRANSPARENCY_INTERPRETERS,
                    "negative": NEGATIVE_TRANSPARENCY_INTERPRETERS,
                    "undetermined": ("transmission_scan",)}
    return {**contract, "program_reference_polarity": contract["image_polarity"],
            "material_polarity_response": assessment, "image_polarity": polarity,
            "medium_process": {"positive": "reversal", "negative": "negative", "undetermined": "custom"}[polarity],
            "compatible_interpreters": interpreters[polarity]}


def nominal_medium_contract(config: DarkroomConfig) -> dict[str, object]:
    """Return the interpreter contract for the developed medium.

    The process owns this contract. Render/scanner presets should interpret the
    returned developed material instead of redefining what the process produced.
    Only the electronic negative contract is implemented today; future media use
    the same keys when they become real pipelines.
    """
    process = config_development_process(config)
    family = normalized_process(getattr(config.film, "medium_family", "film"))
    color_process = normalized_process(getattr(config.film, "color_process", "color"))
    is_mono = is_monochrome_process(config)
    material_is_mono = is_monochrome_material(config)
    chromogenic_mono = color_process == 'chromogenic_monochrome'
    stock_base = chromogenic_base_type(config.film)

    if process in NEGATIVE_PROCESSES or process.endswith("_negative"):
        return {
            "medium_family": family,
            "medium_process": "negative",
            "image_polarity": "negative",
            "view_mode": "transmissive",
            "base_type": stock_base,
            "color_system": (
                "silver_bw"
                if material_is_mono
                else ("silver_on_color_material" if is_mono else "monochrome_dye" if chromogenic_mono else "color_negative_dye")
            ),
            "compatible_interpreters": NEGATIVE_TRANSPARENCY_INTERPRETERS,
        }

    if process in {"slide", "reversal", "positive"}:
        return {
            "medium_family": family,
            "medium_process": process,
            "image_polarity": "positive",
            "view_mode": "transmissive",
            "base_type": stock_base,
            "color_system": (
                "silver_bw"
                if material_is_mono
                else ("silver_on_color_material" if is_mono else "monochrome_dye" if chromogenic_mono else "positive_dye")
            ),
            "compatible_interpreters": POSITIVE_TRANSPARENCY_INTERPRETERS,
        }

    if process in {"instant", "direct_positive"}:
        return {
            "medium_family": family,
            "medium_process": process,
            "image_polarity": "positive",
            "view_mode": "reflective",
            "base_type": "paper_base",
            "color_system": "instant_dye" if process == "instant" else "direct_positive",
            "compatible_interpreters": REFLECTIVE_INTERPRETERS,
        }

    if process == "daguerreotype":
        return {
            "medium_family": family,
            "medium_process": process,
            "image_polarity": "positive",
            "view_mode": "angle_reflective",
            "base_type": "metal_plate",
            "color_system": "metallic_silver",
            "compatible_interpreters": PLATE_INTERPRETERS,
        }

    return {
        "medium_family": family,
        "medium_process": process,
        "image_polarity": "unknown",
        "view_mode": "unknown",
        "base_type": "unknown",
        "color_system": "unknown",
        "compatible_interpreters": (),
    }
