"""Daily preset selection, independent of numerical models and old-key lookup.

This is a presentation catalog, not a migration or an alias table. Variants
remain separate recipes: loading an old key must retain its original values.
"""
from pathlib import Path

EXTERNAL_REVERSAL_PROCESSES = frozenset({
    "k14_like_color_reversal", "k14m_like_color_reversal",
    "k12_like_color_reversal", "selective_1938_like_color_reversal", "k14_ferricyanide_like",
    "controlled_bleach_1935_like", "k11_like_color_reversal",
})

KODACHROME_LIKE_STOCKS = frozenset({
    "kodachrome_1935_like", "kodachrome_1938_like", "kodachrome_type_f_like",
    "kodachrome_professional_type_a_like", "kodachrome_ii_like", "kodachrome_x_like",
    "kodachrome_25_like", "kodachrome_40_type_a_like", "kodachrome_64_like",
    "kodachrome_64_remjet_like", "kodachrome_200_like",
})

CORE_FILM_PRESETS = (KODACHROME_LIKE_STOCKS - {"kodachrome_64_remjet_like"}) | frozenset({
    "clear_modern_negative",
    "silver_stripe_135",
    "warm_consumer_negative",
    "portrait_color_negative",
    "harman_phoenix_ii_d55",
    "documentary_bw_negative",
    "tri_x_400", "foma_ortho_400", "ilfochrome_classic",
    "vivid_balanced_negative",
    "cyan_shadow_warm_highlight_negative",
    "monochrome_push",
    "color_reversal_transparency",
    "monochrome_reversal_transparency",
    "color_reversal_vivid",
    "color_reversal_amber",
    "color_reversal_cobalt",
    "monochrome_fine_negative",
    "monochrome_ortho_negative",
    "monochrome_blue_sensitive_negative",
    "monochrome_reversal_graphic",
})

# Catalog placement only. The stock keeps its native color process for development.
SPECIAL_FILM_PRESETS = KODACHROME_LIKE_STOCKS | frozenset({
    "ilfochrome_classic", "foma_ortho_400",
    "silver_stripe_135",
    "cyan_shadow_warm_highlight_negative", "blue_highlight_negative", "red_rich_negative",
    "color_reversal_amber", "color_reversal_cobalt",
    "monochrome_ortho_negative", "monochrome_blue_sensitive_negative",
})

FILM_GROUPS = ("color", "monochrome", "special")


def film_catalog_sort_key(record):
    return (record["polarity"] == "positive", FILM_GROUPS.index(record["group"]),
            record["name"].casefold(), record["key"].casefold())


CORE_SCANNER_PRESETS = frozenset({
    "neutral_scan",
    "bw_neutral_scan",
    "paper_reflection_scan",
    "warm_consumer_scan",
    "positive_transparency_scan",
    "chrome_saturated_scan",
})

# Retain exact lookup for saved sessions and explicit imports.
ARCHIVED_SCANNER_PRESETS = frozenset({
    "amber_cyan_scan",
    "violet_night_scan",
    "acid_green_scan",
    "red_cobalt_scan",
})

# Four standard programs and one explicitly nonstandard negative-to-positive
# process. Other useful baths are opt-in variants, not deleted recipes.
CORE_DEVELOP_PRESETS = frozenset({
    "d76_stock", "microphen_stock", "p30_dye_bleach",
    *EXTERNAL_REVERSAL_PROCESSES,
    "standard_color_negative", "standard_bw_negative",
    "standard_color_reversal", "standard_bw_reversal",
    "experimental_color_negative_clear_reversal",
})

# These are tone choices on any current scan, not additional scanner identities.
# The original scanner JSONs remain the single source for their measured points
# and remain directly loadable for historical sessions, CLI and sharing.
REFERENCE_TONE_PRESETS = (
    "reference_soft_tone_scan",
    "reference_deep_tone_scan",
)


def is_internal_preset_name(name: str) -> bool:
    return name.lower().startswith(("diagnostic_", "accident_", "experimental_"))


def is_listed_builtin(kind: str, key: str) -> bool:
    if kind == "scanner" and key in ARCHIVED_SCANNER_PRESETS:
        return False
    if kind == "develop" and key in CORE_DEVELOP_PRESETS:
        return True
    # high_contrast_push represents this pair in the extended picker.
    # Both original grain structures remain addressable by key.
    if kind == "film" and key == "deep_shadow_negative":
        return False
    return not is_internal_preset_name(key)


def public_builtin_preset_names(directory: Path, kind: str | None = None) -> set[str]:
    return {path.stem for path in directory.glob("*.json")
            if is_listed_builtin(kind or directory.name, path.stem)}
