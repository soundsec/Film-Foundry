"""Equal-reactivity colored and colorless couplers within one emulsion."""
import numpy as np


def mixture(rows):
    if not any("masking_coupler" in r for r in rows):
        return ()
    return tuple((r["masking_coupler"]["fraction"], tuple(r["masking_coupler"]["density_rgb"]))
                 if "masking_coupler" in r else (0., (0., 0., 0.)) for r in rows)


def shares(specs, survival):
    # Coupling consumes both species proportionally. A selective bleach
    # removes colored sites, changing the mixture available in later baths.
    initial = np.asarray([fraction for fraction, _ in specs], np.float64)
    colored = initial * survival
    total = (1. - initial) + colored
    return np.divide(colored, total, out=np.zeros_like(colored), where=total > 0).astype(np.float32)


def remaining(state, specs):
    if not specs:
        return None, None
    amounts = state.coupler * shares(specs, state.masking_coupler_remaining)
    density = amounts @ np.asarray([rgb for _, rgb in specs], np.float32)
    if state.emulsion_coverage is not None:
        coverage = state.emulsion_coverage[..., None]
        np.divide(density, coverage, out=density, where=coverage > 0)
    return amounts, density


def layer_manifest(stack):
    from film_foundry.contracts.coating_stack import has_masking_couplers
    if not has_masking_couplers(stack):
        return None
    return [{"id": row["id"], "record": row["record"],
             **row.get("masking_coupler", {"fraction": 0., "density_rgb": [0., 0., 0.]})}
            for row in stack["layers"] if row["kind"] == "emulsion"]


def declared_layers(metadata):
    model = metadata.get("film_process_model", {})
    declared = model.get("colored_coupler_layers")
    expected = layer_manifest(model.get("coating_stack"))
    if declared != expected:
        raise ValueError("Colored coupler layers disagree with the archived coating stack")
    return declared


def validate_amounts(amounts, shape, layers):
    if (not layers or amounts.shape != (*shape, len(layers)) or amounts.dtype != np.float32
            or not np.isfinite(amounts).all() or np.any(amounts < 0.)):
        raise ValueError("Invalid per-layer colored coupler inventory")
    amounts.setflags(write=False)


def archive_fields(medium):
    layers = declared_layers(medium.metadata)
    amounts = getattr(medium, "colored_coupler_amounts", None)
    if (layers is None) != (amounts is None):
        raise ValueError("Load the full developed medium to export its colored coupler inventory")
    return {} if amounts is None else {"colored_coupler_amounts": amounts}


def read(data, metadata, *, load):
    layers = declared_layers(metadata)
    present = "colored_coupler_amounts" in data.files
    if bool(layers) != present:
        raise ValueError("Missing or undeclared colored coupler inventory")
    return data["colored_coupler_amounts"] if load and present else None
