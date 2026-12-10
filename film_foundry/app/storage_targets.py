"""Native quantities that can be prepared from a workspace storage lot."""
from dataclasses import asdict, dataclass
from math import exp, isfinite, log
from operator import getitem
from functools import reduce

from .storage_book import cumulative_loss


@dataclass(frozen=True)
class Quantity:
    path: tuple
    mode: str = "remaining"
    default: float = 1.

    def baseline(self, data):
        parent = reduce(getitem, self.path[:-1], data)
        return parent.get(self.path[-1], self.default)

    def apply(self, data, base, loss):
        if not loss:
            value = base
        elif self.mode == "ev":
            value = base - loss / log(2.)
        elif self.mode == "inverse":
            if loss > 700:
                raise ValueError("Stored photosensitivity exceeds the material's exposure range")
            value = base * exp(loss)
        elif self.mode == "exhaustion":
            value = 1. - (1. - base) * exp(-loss)
        else:
            value = base * exp(-loss)
        if not isfinite(value):
            raise ValueError("Derived material quantity exceeds its range")
        reduce(getitem, self.path[:-1], data)[self.path[-1]] = value


def film_targets(data):
    film, chem = data["film"], data["chemistry"]
    stock = "film / " + film["name"]
    recipe = chem["developer_name"]
    targets = {stock: {}}
    stack = film.get("coating_stack")
    if stack and stack.get("mode", "ordered") == "ordered":
        for i, layer in enumerate(stack["layers"]):
            if layer["kind"] == "emulsion":
                targets[stock][layer["id"]] = Quantity(("film", "coating_stack", "layers", i, "speed_ev"), "ev", 0.)
    else:
        targets[stock]["relative_sensitivity"] = Quantity(("film", "stored_speed_remaining"))
    program = chem.get("coating_program")
    overrides = {r["bath"] for r in chem.get("bath_overrides") or ()}
    if program:
        overridden = {row.get("bath") for i, row in enumerate(program["sequence"], 1) if i in overrides}
        for bath, row in program["objects"]["working_baths"].items():
            path = ("chemistry", "coating_program", "objects", "working_baths", bath)
            fields = {}
            if "product" in row:
                fields["coupler_for:" + row["product"]] = Quantity((*path, "equivalents_per_pixel"))
            if "nucleator_dose" in row:
                fields["active_nucleator_dose"] = Quantity((*path, "nucleator_dose"))
            if "silver_solution" in row:
                for key in ("direct_per_s", "dissolve_per_s", "deposit_per_s_per_silver"):
                    fields[key] = Quantity((*path, "silver_solution", key))
            elif bath not in overridden and row["action"] in ("develop_silver", "develop_color", "condition_silver",
                                                             "bleach_silver", "fix_halide"):
                fields["active_fraction"] = Quantity((*path, "active_fraction"))
            if fields:
                targets[f"{recipe} / {bath}"] = fields
    for group in ("process_steps", "bath_overrides"):
        for i, row in enumerate(chem.get(group) or ()):
            if group == "process_steps" and i + 1 in overrides:
                continue
            solution = row.get("solution")
            if not solution:
                if group == "process_steps" and row["action"] in ("develop_silver", "develop_color", "bleach_silver", "fix_halide"):
                    targets[f"{recipe} / {group} {i+1} / {row['action']}"] = {
                        "active_fraction": Quantity(("chemistry", group, i, "strength"))}
                continue
            path = ("chemistry", group, i, "solution")
            def active(spec):
                return spec.get("reagent") or spec.get("action") or row["action"]
            fields = {active(solution): Quantity((*path, "activity_remaining"))}
            if "secondary" in solution:
                fields[active(solution["secondary"])] = Quantity((*path, "secondary", "activity_remaining"))
            if solution.get("hardener_g_l"):
                fields["hardener"] = Quantity((*path, "hardener_activity_remaining"),
                                             default=solution.get("activity_remaining", 1.))
            index = row.get("bath", i + 1)
            targets[f"{recipe} / {group} {index} / {active(solution)}"] = fields
    if not program and not chem.get("bath_overrides") and not chem.get("process_steps"):
        for drug in ("developer", "fixer"):
            targets[f"{recipe} / {drug}"] = {"effective_reserve": Quantity(("chemistry", drug + "_exhaustion"),
                                                                           "exhaustion", 0.)}
    return targets


def sheet_targets(kind, data):
    targets = {}
    stock = {}
    if "sensitizer_remaining" in data:
        stock["sensitizer_remaining"] = Quantity(("sensitizer_remaining",))
    elif "sensitivity_remaining" in data:
        stock["sensitivity_remaining"] = Quantity(("sensitivity_remaining",))
    elif "half_exposure" in data:
        stock["relative_sensitivity"] = Quantity(("half_exposure",), "inverse")
    if stock:
        targets[kind + " / stock"] = stock
    pod = {key: Quantity((key,)) for key in ("developer_capacity", "alkali_capacity", "neutralizer_capacity")
           if key in data}
    if pod:
        targets[kind + " / pod"] = pod
    return targets


def sheet_bath_fields(module, operation, path=()):
    from .material_operations import parameter_spec
    return {key: Quantity((*path, key), default=parameter.default)
            for key, parameter in parameter_spec(module, operation).items()
            if key == "activity" or key.endswith("_activity")}


def resolve_targets(data, targets, book, *, baseline=False):
    for target, fields in targets.items():
        lot_id = book["selected"].get(target)
        if lot_id is None:
            continue
        lot = book["lots"][lot_id]
        if fields.keys() != lot["baseline"].keys():
            raise ValueError(f"Selected lot no longer matches the components in {target}")
        losses = cumulative_loss(book, lot_id)
        for key, field in fields.items():
            field.apply(data, lot["baseline"][key], 0. if baseline else losses[key])
    return data


def resolve_film(config, book, *, baseline=False):
    if not book or not book["selected"]:
        return config
    from film_foundry.model.config import DarkroomConfig
    data = asdict(config)
    targets = film_targets(data)
    if not baseline and (config.film.storage_history or config.film.material_degradation):
        stock = "film / " + config.film.name
        lot = book["selected"].get(stock)
        if lot and any(cumulative_loss(book, lot).values()):
            raise ValueError("Use one storage history for the same film sensitivity")
    return DarkroomConfig.from_dict(resolve_targets(data, targets, book, baseline=baseline))
