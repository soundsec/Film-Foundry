"""Support-bound passive coatings. Pool axes are y, x, coating, (Ag, salt, coverage)."""
import numpy as np


def layer_definitions(stack):
    if not stack or stack.get("mode", "ordered") != "ordered":
        return ()
    return tuple({"id": row["id"], **row["non_imaging"]} for row in stack["layers"] if "non_imaging" in row)


def initial_pools(specs):
    if not specs:
        return None
    pools = np.empty((1, 1, len(specs), 3), np.float32)
    pools[..., 0] = [spec["initial_silver"] for spec in specs]
    pools[..., 1] = 0.
    pools[..., 2] = 1.
    return pools


def archive_fields(medium):
    pools = getattr(medium, "non_imaging_pools", None)
    if pools is not None:
        return {"non_imaging_pools": pools}
    if medium.metadata.get("film_process_model", {}).get("non_imaging_layers"):
        raise ValueError("Load the complete developed medium before exporting its non-imaging inventories")
    return {}


def validate_pools(pools, shape, specs):
    if pools is None:
        if specs:
            raise ValueError("Missing non-imaging coating inventories")
        return
    if (pools.ndim != 4 or pools.dtype != np.float32 or pools.shape[:2] not in ((1, 1), tuple(shape))
            or not pools.shape[2] or pools.shape[3] != 3
            or specs is not None and pools.shape[2] != len(specs)):
        raise ValueError("Non-imaging inventory geometry differs from the material")
    low, high = pools.min(), pools.max()
    if not np.isfinite(low) or not np.isfinite(high) or low < 0 or pools[..., 2].max() > 1:
        raise ValueError("Invalid non-imaging coating inventory")
    if specs is not None:
        for i, spec in enumerate(specs):
            for start in range(0, pools.shape[0], 128):
                v = pools[start:start+128, :, i]
                if "deposition_pore" in spec:
                    if np.any((v[..., 2] == 0.) & ((v[..., 0] > 0.) | (v[..., 1] > 0.))):
                        raise ValueError("Deposited silver requires surviving coating")
                    continue  # This open inventory can receive silver from the emulsion.
                limit = v[..., 2] * spec["initial_silver"]
                if np.any(v[..., 0] + v[..., 1] > limit + 2e-6 * np.maximum(1., limit)):
                    raise ValueError("Non-imaging silver exceeds initial stock")


def optical_density(pools, specs):
    coefficients = np.asarray([[s["silver_density_rgb"], s["salt_density_rgb"], s["permanent_density_rgb"]]
                               for s in specs], np.float32)
    return np.einsum("...lk,lkc->...c", pools, coefficients)


def reaction_rate(step, contact):
    rate = np.float32(np.clip(step.strength, 0., 1.))
    return rate if contact is None else rate * np.asarray(contact)[..., None]


def expand_pools(state):
    pools = state.non_imaging_pools
    if pools.shape[:2] != state.halide.shape[:2]:
        state.non_imaging_pools = np.broadcast_to(pools, (*state.halide.shape[:2], *pools.shape[2:])).copy()


def transfer(state, action, rate, changes):
    if np.size(rate) > 1:
        expand_pools(state)
    pools = state.non_imaging_pools
    fixing = action == "fix_halide"
    source = pools[..., 1 if fixing else 0]
    moved = source * rate
    source -= moved
    pixels = state.halide.shape[0] * state.halide.shape[1]
    amount = float(moved.sum(dtype=np.float64)) * (pixels // (pools.shape[0] * pools.shape[1]))
    if action == "bleach_silver":
        pools[..., 1] += moved
    if changes is not None:
        if not fixing:
            changes["non_imaging_silver"] = -amount
        if fixing or action == "bleach_silver":
            changes["non_imaging_salt"] = -amount if fixing else amount
    return amount


def iodize_silver(state, rate, changes):
    """Keep converted passive silver at its original coating until fixing."""
    if np.size(rate) > 1:
        expand_pools(state)
    pools = state.non_imaging_pools
    moved = pools[..., 0] * rate
    pools[..., 0] -= moved
    pools[..., 1] += moved
    copies = state.halide.shape[0] * state.halide.shape[1] // (moved.shape[0] * moved.shape[1])
    totals = moved.sum(axis=(0, 1), dtype=np.float64) * copies
    amount = float(totals.sum())
    if changes is not None:
        changes.update(non_imaging_silver=-amount, non_imaging_salt=amount)
        for i, value in enumerate(totals):
            changes[f"non_imaging_silver_to_salt_layer_{i}"] = float(value)
    return moved, amount
