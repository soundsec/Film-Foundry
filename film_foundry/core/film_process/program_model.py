"""Descriptions of actions, process programs, material pairing and execution results."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import isfinite

from film_foundry.contracts.photochemistry import validate_reaction_profile
from .model import FilmFinalMedium, FilmProcessState
from .substances import BathCoupler
from .formation_history import BathFormationResponse
from .wet_exposure import WetLightPath
from .silver_contact import SilverContact


class FilmProcessAction(str, Enum):
    DEVELOP_SILVER = "develop_silver"
    DEVELOP_COLOR = "develop_color"
    ACTIVATE_REMAINING_HALIDE = "activate_remaining_halide"
    ABSORB_REVERSAL_AGENT = "absorb_reversal_agent"
    BLEACH_SILVER = "bleach_silver"
    REHALOGENATE_AND_BLEACH_DYE = "rehalogenate_and_bleach_dye"
    CONDITION_SILVER = "condition_silver"
    WASH_PORE_LIQUOR = "wash_pore_liquor"
    BLEACH_MASK_DYE = "bleach_mask_dye"
    FIX_HALIDE = "fix_halide"
    REMOVE_SILVER = "remove_silver"
    DESTROY_DYE = "destroy_dye"
    SILVER_DYE_BLEACH = "silver_dye_bleach"
    REMOVE_AUXILIARY = "remove_auxiliary"
    REMOVE_EMULSION = "remove_emulsion"
    SHEAR_EMULSION = "shear_emulsion"
    AGE_LATENT = 'age_latent'
    LIGHT_RESIDUAL_HALIDE = 'light_residual_halide'


@dataclass(frozen=True, slots=True)
class CompatibilityProfile:
    """Reduced material--process compatibility used for cross processing.

    Rate-like efficiencies are losses bounded to ``[0, 1]`` at use sites.
    ``dye_coupling`` and ``layer_balance`` are ratios and may exceed one;
    they remain capacity/rate bounded by the receiving material pools.
    """

    silver_development: float = 1.0
    dye_coupling: float = 1.0
    activation: float = 1.0
    silver_bleach: float = 1.0
    halide_fixing: float = 1.0
    silver_removal: float = 1.0
    dye_stability: float = 1.0
    auxiliary_removal: float = 1.0
    mask_bleach: float = 1.0
    mask_bleach_dye_damage: float = 0.16
    layer_balance: tuple[float, ...] | None = None
    dye_attack_l_mmol_s: float = .002
    time_response: dict | None = None
    reaction_profile: dict | None = None
    dye_records: tuple[str, ...] | None = None
    silver_dye_bleach: float = 1.0

    def __post_init__(self):
        if self.reaction_profile is not None:
            object.__setattr__(self, "reaction_profile", validate_reaction_profile(self.reaction_profile))


@dataclass(frozen=True, slots=True)
class FilmProcessStep:
    action: FilmProcessAction
    strength: float = 1.0
    label: str = ""
    layer_selectivity: tuple[float, ...] | None = None
    dye_coupling_ratio: tuple[float, ...] | None = None
    # Reduced spatial kinetics evaluated from the already-frozen material
    # developability field.  These values alter conversion rate, never the
    # latent state itself.
    developability_gamma: float = 1.0
    highlight_compensation: float = 0.0
    # ``compatibility`` derives dye loss from material--process mismatch;
    # ``explicit`` uses this step's strength as a declared process accident.
    dye_destruction_basis: str = "compatibility"
    # Explicit source row survives expansion into reaction substeps. None is
    # the historical one-operator-per-stage convention for built-in programs.
    bath_index: int | None = None
    bath_entry: bool = True
    reaction_window: tuple[float,float] | None = None
    chemical_contact: tuple[float,float,float] | None = None
    chemical_placement: tuple[float,float,float] | None = None
    process_event_index: int | None = None
    formation_response: BathFormationResponse | None = None
    time_history: dict | None = None
    reagent: str | None = None
    fixer_tank: dict | None = None
    reversal_transfer: dict | None = None
    fix_targets: tuple[str, ...] | None = None
    bath_coupler: BathCoupler | None = None
    printing_light: tuple[tuple[float, float, float], str] | None = None
    wet_path: WetLightPath | None = None
    nucleator_dose: float | None = None
    unconditioned_bleach_fraction: float | None = None
    printing_wavelength_nm: float | None = None
    printing_spectrum: tuple[tuple[float, ...], tuple[float, ...]] | None = None
    silver_contact: SilverContact | None = None
    pore_wash_event: dict | None = None
    bath_conditions: tuple[float, float] | None = None  # minutes, degrees Celsius
    front_depth: float | None = None  # fraction of the ordered active emulsion stack

    @property
    def leaves_pore_liquor(self):
        return self.action == FilmProcessAction.WASH_PORE_LIQUOR or bool(
            self.silver_contact and self.silver_contact.retained_fraction)

    def pore_liquor_after(self, incoming):
        if self.printing_light is not None or self.wet_path is not None:
            return incoming
        return self.leaves_pore_liquor

    def __post_init__(self):
        from film_foundry.contracts.process_steps import validate_front_depth
        validate_front_depth(self.action, self.front_depth)
        if self.bath_conditions is not None:
            from film_foundry.contracts.process_steps import validate_process_conditions
            minutes, temperature = self.bath_conditions
            validate_process_conditions({"time_min": minutes, "temperature_c": temperature})
            if self.silver_contact is not None and self.silver_contact.seconds != 60. * minutes:
                raise ValueError("Silver contact duration must match its bath time")
        if self.action == FilmProcessAction.WASH_PORE_LIQUOR or self.pore_wash_event is not None:
            if (self.action != FilmProcessAction.WASH_PORE_LIQUOR or self.process_event_index is None
                    or self.bath_entry or not isinstance(self.pore_wash_event, dict)
                    or self.pore_wash_event.get("kind") != "wash"):
                raise ValueError("A pore wash must reference a scheduled water wash")
        if self.silver_contact is not None:
            if (not isinstance(self.silver_contact, SilverContact)
                    or self.action not in (FilmProcessAction.DEVELOP_SILVER, FilmProcessAction.DEVELOP_COLOR) or self.strength != 1.
                    or self.layer_selectivity is not None or self.developability_gamma != 1.
                    or self.highlight_compensation != 0. or self.formation_response is not None
                    or self.reagent is not None):
                raise ValueError("Explicit silver contact owns its working solution and development kinetics")
            solution = self.silver_contact.solution
            if self.nucleator_dose is not None and solution.nucleator_half_doses_per_s:
                raise ValueError("Choose an integrated nucleator dose or a dose rate")
            solution.rate_scale(self.bath_conditions[1] if self.bath_conditions is not None else None)
            if self.action == FilmProcessAction.DEVELOP_COLOR:
                if self.bath_coupler is None or self.dye_coupling_ratio is not None:
                    raise ValueError("Explicit chromogenic development requires its external coupler in reaction equivalents")
                if solution.deposit_per_s_per_silver and solution.deposition_reductant is None:
                    raise ValueError("Declare which reductant drives physical deposition in the color bath")
            elif solution.deposition_reductant == "color_developer":
                raise ValueError("A chromogenic deposition route needs a color development bath")
        fraction = self.unconditioned_bleach_fraction
        if fraction is not None and (self.action != FilmProcessAction.BLEACH_SILVER
                                     or type(fraction) not in (float, int) or not 0 <= fraction <= 1):
            raise ValueError("Unconditioned silver accessibility requires a bleach and a fraction in [0, 1]")
        if self.nucleator_dose is not None:
            if (self.action not in (FilmProcessAction.DEVELOP_SILVER, FilmProcessAction.DEVELOP_COLOR)
                    or type(self.nucleator_dose) not in (float, int)
                    or not isfinite(self.nucleator_dose) or self.nucleator_dose < 0):
                raise ValueError("A developer nucleator requires a finite nonnegative relative dose")
        if self.bath_coupler is not None and (self.action != FilmProcessAction.DEVELOP_COLOR
                                              or not isinstance(self.bath_coupler, BathCoupler)):
            raise ValueError("A bath coupler requires a color-development step")


@dataclass(frozen=True, slots=True)
class FilmProcessProgram:
    key: str
    steps: tuple[FilmProcessStep, ...]
    output_polarity: str
    view_mode: str = "transmissive"
    compatible_interpreters: tuple[str, ...] = ()

    def __post_init__(self):
        wet = False
        for step in self.steps:
            wash = step.action == FilmProcessAction.WASH_PORE_LIQUOR
            if wash and not wet:
                raise ValueError("A pore wash requires retained liquor")
            if wet and not wash and step.silver_contact is None and step.printing_light is None and step.wet_path is None:
                raise ValueError("Retained pore liquor needs a following silver contact")
            wet = step.pore_liquor_after(wet)
        if wet:
            raise ValueError("Retained pore liquor needs a following silver contact")


@dataclass(frozen=True, slots=True)
class FilmProcessStepReport:
    label: str
    action: str
    reacted_amount: float
    strength: float = 1.0
    developability_gamma: float = 1.0
    highlight_compensation: float = 0.0
    dye_destruction_basis: str = ""
    material_response: dict | None = None
    pool_changes: dict[str, float] | None = None
    fixer_balance: dict[str, float | None] | None = None
    reversal_transfer: dict | None = None
    bath_dye_product: str | None = None

    def __post_init__(self):
        # Older checkpoints with separate pool changes also saved a mixed-unit sum.
        if (self.action == "bleach_mask_dye" and "masking_coupler_remaining" in (self.pool_changes or {})
                and "colored_coupler_bleached" not in self.pool_changes):
            object.__setattr__(self, "reacted_amount", -self.pool_changes["masking_coupler_remaining"])


@dataclass(frozen=True, slots=True)
class FilmProcessResult:
    final_medium: FilmFinalMedium
    state: FilmProcessState
    trace: tuple[FilmProcessStepReport, ...]
