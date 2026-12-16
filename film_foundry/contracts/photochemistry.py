"""Versioned, declarative registrations for the reduced silver-halide film engine."""
from __future__ import annotations

import math


MODEL = "film_bath_response_v1"
EVIDENCE_MODEL = "film_bath_response_v2"

# A registered identity selects an existing reaction. The tables describe
# chemical roles; quantitative capacity is owned by the material pools.
REAGENT_ACTIONS = {
    "silver_developer": "develop_silver",
    "color_developer": "develop_color",
    "cd_3": "develop_color",
    "cd_4": "develop_color",
    "rehalogenating_bleach": "bleach_silver",
    "iodizing_dye_bleach": "silver_dye_bleach",
    "reversal_silver_bleach": "remove_silver",
    "thiosulfate_fixer": "fix_halide",
}
REACTION_POOLS = {
    "develop_silver": ("halide", "metallic_silver"),
    "develop_color": ("halide", "metallic_silver", "coupler", "dye"),
    "bleach_silver": ("metallic_silver", "bleached_halide"),
    "silver_dye_bleach": ("metallic_silver", "dye", "bath_dye"),
    "remove_silver": ("metallic_silver",),
    "fix_halide": ("halide", "bleached_halide"),
}
_CHEMISTRY_SOURCES = {
    "develop_silver": "ILFORD, Reversal Processing, First developer",
    "develop_color": "Kodak H-24.07, Process ECN-2 Steps, Developer",
    "bleach_silver": "Kodak H-24.07, Process ECN-2 Steps, Bleach",
    "silver_dye_bleach": "US 4304846 A, silver dye bleach process",
    "remove_silver": "ILFORD, Reversal Processing, Bleach",
    "fix_halide": "Kodak H-24.07, Process ECN-2 Steps, Fixer",
}
MATERIAL_DEFAULTS = {
    "generic": {},
    "silver_image_gelatin": {
        "develop_color": {
            "dye_yield_factor": 0.0,
            "source": "No dye-forming coupler in this material class; Kodak Z-119, ch. 1, Color Developer",
        },
    },
}

# Product remains in the emulsion until fixing. Untyped dye bleach retains
# the older direct-to-bath silver balance.
DYE_BLEACH_SILVER_PRODUCTS = {"iodizing_dye_bleach": "silver_iodide"}


def action_for_reagent(reagent):
    if not isinstance(reagent, str) or reagent not in REAGENT_ACTIONS:
        raise ValueError(f"Unknown working-bath reagent: {reagent!r}")
    return REAGENT_ACTIONS[reagent]


def _rules(raw, actions, *, material_selectivity=False):
    if not isinstance(raw, dict) or set(raw) - actions.keys():
        raise ValueError("Unknown reaction profile key")
    result = {}
    for key, rule in raw.items():
        allowed = {"conversion_factor", "source"}
        if material_selectivity and actions[key] == "develop_silver":
            allowed.update(("developability_gamma", "silver_growth"))
        if actions[key] == "develop_color":
            allowed.add("dye_yield_factor")
            if material_selectivity:
                allowed.add("dye_yield_by_record")
        if not isinstance(rule, dict) or set(rule) - allowed or not (rule.keys() - {"source"}):
            raise ValueError(f"Invalid reaction rule for {key}")
        clean = {}
        for field, value in rule.items():
            if field == "source":
                if not isinstance(value, str) or not value.strip() or len(value) > 512:
                    raise ValueError("Reaction source must be a nonempty reference")
            elif field == "dye_yield_by_record":
                if not isinstance(value, dict) or not value or value.keys() - {"R", "G", "B"}:
                    raise ValueError("Declare one or more R, G, B dye yield factors")
                if any(type(v) not in (int, float) or not 0 <= v <= 2 for v in value.values()):
                    raise ValueError("Record dye yield factors must be between 0 and 2")
                value = {record: float(v) for record, v in value.items()}
            elif field == "silver_growth":
                bounds = {"initial_rate_factor": (0.0001, 16.), "silver_feedback_gain": (0., 64.)}
                if not isinstance(value, dict) or value.keys() != bounds.keys():
                    raise ValueError("Declare the initial rate and silver feedback for silver_growth")
                for name, (low, high) in bounds.items():
                    number = value[name]
                    if type(number) not in (float, int) or not low <= number <= high:
                        raise ValueError(f"{name} must be between {low} and {high}")
                value = {name: float(value[name]) for name in bounds}
            else:
                lower, upper = {"dye_yield_factor": (0., 2.), "developability_gamma": (.25, 3.)}.get(field, (0., 1.))
                if type(value) not in (int, float) or not math.isfinite(value) or not lower <= value <= upper:
                    raise ValueError(f"{field} must be between {lower} and {upper}")
                value = float(value)
            clean[field] = value
        result[key] = clean
    return result


def validate_reaction_profile(raw):
    if raw is None:
        return None
    if isinstance(raw, dict) and raw.get("model") == EVIDENCE_MODEL:
        return _validate_evidence_profile(raw)
    if not isinstance(raw, dict) or set(raw) - {"model", "base", "actions", "reagents"} or raw.get("model") != MODEL:
        raise ValueError("Invalid material reaction profile")
    base = raw.get("base", "generic")
    if not isinstance(base, str) or base not in MATERIAL_DEFAULTS:
        raise ValueError("Unknown material reaction base")
    return {
        "model": MODEL, "base": base,
        "actions": _rules(raw.get("actions", {}), {key: key for key in REACTION_POOLS}),
        "reagents": _rules(raw.get("reagents", {}), REAGENT_ACTIONS),
    }


def _reference_text(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise ValueError(f"{label} must contain a short nonempty reference or description")
    return value.strip()


def _response_fields(action):
    if action == "develop_color":
        return ("conversion_factor", "dye_yield_factor")
    return ("conversion_factor",)


def _validate_evidence_profile(raw):
    if set(raw) - {"model", "composition", "analogues", "reagents", "fixer_interaction"}:
        raise ValueError("Unknown evidence profile field")
    composition = raw.get("composition")
    keys = {"sensitive_phase", "incorporated_couplers", "basis", "source"}
    if not isinstance(composition, dict) or set(composition) != keys:
        raise ValueError("Declare the sensitive phase, incorporated couplers and their evidence")
    if composition["sensitive_phase"] != "silver_halide":
        raise ValueError("This film reaction model requires a silver-halide sensitive phase")
    couplers = composition["incorporated_couplers"]
    if couplers not in ("absent", "present", "unknown"):
        raise ValueError("Invalid incorporated coupler status")
    if composition["basis"] not in ("design", "documented", "inferred"):
        raise ValueError("Invalid composition evidence basis")
    composition = {**composition, "source": _reference_text(composition["source"], "composition.source")}
    direct = _rules(raw.get("reagents", {}), REAGENT_ACTIONS, material_selectivity=True)
    for reagent, rule in direct.items():
        if not rule.get("source"):
            raise ValueError(f"Provide the target material source for {reagent}")
        if couplers == "absent" and (rule.get("dye_yield_factor", 0) > 0
                                     or any(rule.get("dye_yield_by_record", {}).values())):
            raise ValueError("Positive dye yield requires a coupler supply")

    analogues = {}
    entries = raw.get("analogues", {})
    if not isinstance(entries, dict):
        raise ValueError("Reaction analogues must be grouped by reagent")
    for reagent, parameters in entries.items():
        fields = _response_fields(action_for_reagent(reagent))
        if not isinstance(parameters, dict) or not parameters or set(parameters).difference(fields):
            raise ValueError(f"Invalid analogue fields for {reagent}")
        analogues[reagent] = {}
        for field, note in parameters.items():
            if field == "dye_yield_factor" and couplers == "absent":
                raise ValueError("Coupler-free material cannot borrow a dye coupling response")
            if not isinstance(note, dict) or set(note) != {"material", "shared_property", "observation", "source"}:
                raise ValueError("An analogue needs a material, shared property, observation and source")
            analogues[reagent][field] = {key: _reference_text(value, key) for key, value in note.items()}
    result = {"model": EVIDENCE_MODEL, "composition": composition, "reagents": direct, "analogues": analogues}
    if "fixer_interaction" in raw:
        result["fixer_interaction"] = _fixer_interaction(raw["fixer_interaction"])
    return result


def _fixer_interaction(raw):
    groups = {"conversion_factors": {"halide", "bleached_halide"},
              "pickup_ml_m2": {"emulsion", "back_coating", "support_surface"}}
    if not isinstance(raw, dict) or set(raw) - (groups.keys() | {"basis", "source"}):
        raise ValueError("Invalid thiosulfate fixing interaction")
    if raw.get("basis") not in ("design", "documented", "inferred"):
        raise ValueError("Declare the basis for this material–fixer interaction")
    result = {"basis": raw["basis"], "source": _reference_text(raw.get("source"), "fixer source")}
    for group, components in groups.items():
        if group not in raw:
            continue
        row = raw[group]
        if not isinstance(row, dict) or not row or row.keys() - components:
            raise ValueError(f"Invalid {group} components")
        for value in row.values():
            if type(value) not in (float, int) or not math.isfinite(value) or value < 0 or (group == "conversion_factors" and value > 1):
                raise ValueError(f"Invalid {group} coefficient")
        result[group] = dict(row)
    if not groups.keys() & result.keys():
        raise ValueError("Declare a fixing response or a solution pickup")
    return result


def _evidence_response(profile, action, reagent):
    composition = profile["composition"]
    couplers = composition["incorporated_couplers"]
    family = {"absent": "silver_halide_without_incorporated_couplers",
              "present": "chromogenic_silver_halide",
              "unknown": "silver_halide"}[couplers]
    fields = _response_fields(action)
    factors = {}
    origins = dict.fromkeys(fields, "unquantified")
    sources = {}
    analogues = profile["analogues"].get(reagent, {})
    direct = profile["reagents"].get(reagent, {})
    fields = (*fields, *(key for key in ("developability_gamma", "silver_growth", "dye_yield_by_record") if key in direct))
    for field in fields:
        if field in direct:
            factors[field] = direct[field]
            origins[field] = "material_reagent"
            sources[field] = direct["source"]
    if action == "develop_color" and couplers == "absent" and "dye_yield_factor" not in factors:
        factors["dye_yield_factor"] = 0.0
        origins["dye_yield_factor"] = "composition_constraint"
        sources["dye_yield_factor"] = composition["source"]
    return {"model": EVIDENCE_MODEL, "family": family, "composition": dict(composition),
            **({"fixer_interaction": profile["fixer_interaction"]} if reagent == "thiosulfate_fixer" and "fixer_interaction" in profile else {}),
            "action": action, "reagent": reagent, "mechanism_source": _CHEMISTRY_SOURCES[action],
            "pools": list(REACTION_POOLS[action]),
            "factors": factors, "origins": origins, "sources": sources,
            "analogues": {field: dict(note) for field, note in analogues.items()}}


def resolve_response(profile, action, reagent=None):
    """Resolve each coefficient independently so a partial override keeps its parent."""
    if reagent is not None and action_for_reagent(reagent) != action:
        raise ValueError("Reagent and bath action disagree")
    if profile is None:
        # Every caller here supplies a reduced AgX film state. The presence
        # or exhaustion of an in-process dye pool cannot identify a coating.
        profile = {"model": EVIDENCE_MODEL, "reagents": {}, "analogues": {},
                   "composition": {"sensitive_phase": "silver_halide", "incorporated_couplers": "unknown",
                                   "basis": "inferred", "source": "FilmProcessState.halide (model inventory)"}}
    if profile["model"] == EVIDENCE_MODEL:
        return _include_silver_product(_evidence_response(profile, action, reagent), reagent)
    fields = _response_fields(action)
    factors = dict.fromkeys(fields, 1.0)
    origins = dict.fromkeys(fields, "engine_default")
    sources = {}
    levels = (
        ("material_base", MATERIAL_DEFAULTS[profile["base"]].get(action, {})),
        ("material_action", profile["actions"].get(action, {})),
        ("material_reagent", profile["reagents"].get(reagent, {})),
    )
    for origin, rule in levels:
        for field in fields:
            if field in rule:
                factors[field] = rule[field]
                origins[field] = origin
                sources[field] = rule.get("source")
    return _include_silver_product({"action": action, "reagent": reagent, "pools": list(REACTION_POOLS[action]),
                                   "factors": factors, "origins": origins, "sources": sources}, reagent)


def _include_silver_product(record, reagent):
    if reagent in DYE_BLEACH_SILVER_PRODUCTS:
        record["silver_product"] = DYE_BLEACH_SILVER_PRODUCTS[reagent]
        record["pools"].append("bleached_halide")
    return record
