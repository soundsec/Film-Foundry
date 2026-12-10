"""Versioned workspace lots. A split references an immutable prefix of its parent's intervals."""
from copy import deepcopy
from datetime import date, datetime
from math import isfinite

from film_foundry.core.film_process.component_storage import StorageCondition, advance_dark_loss


def empty_book():
    return {"model": "storage_lots_v1", "lots": {}, "selected": {}}


def _day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected an ISO calendar date")
    return date.fromisoformat(value)


def storage_time(value):
    """Local project time, optionally to the minute for short-lived mixed solutions."""
    if isinstance(value, str) and len(value) == 16 and value[10] in (" ", "T"):
        stamp = datetime.fromisoformat(value)
        if stamp.isoformat(timespec="minutes") == value.replace(" ", "T"):
            return stamp
    return datetime.combine(_day(value), datetime.min.time())


def _stamp(value):
    stamp = storage_time(value)
    return stamp.isoformat(timespec="minutes") if stamp.time() != datetime.min.time() else stamp.date().isoformat()


def _name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A storage identifier is required")


def _fields(value, names):
    if not isinstance(value, dict) or set(value) != set(names):
        raise ValueError("Invalid storage record fields")


def _rates(rates, baseline):
    if not isinstance(rates, dict) or rates.keys() - baseline.keys():
        raise ValueError("Storage curve refers to an unknown component")
    for curve in rates.values():
        if not isinstance(curve, dict) or set(curve) not in ({"half_life_days", "shape"},
                                                            {"half_life_days", "shape", "basis", "source"}):
            raise ValueError("Invalid component storage curve")
        if "basis" in curve:
            if curve["basis"] not in ("design", "analogy", "measured"):
                raise ValueError("Unknown basis for component curve")
            _name(curve["source"])
        for key, low, high in (("half_life_days", .001, 3650000.), ("shape", .1, 10.)):
            n = curve[key]
            if type(n) not in (int, float) or not low <= n <= high:
                raise ValueError(f"Storage curve {key} must be in [{low}, {high}]")


def _condition(value):
    _fields(value, ("environment", "temperature_c", "relative_humidity"))
    StorageCondition(**value)


def _prefix(book, lot_id):
    lots = book["lots"]
    trail = []
    seen = set()
    count = None
    while lot_id is not None:
        if lot_id in seen or lot_id not in lots:
            raise ValueError("Invalid storage lot ancestry")
        seen.add(lot_id)
        lot = lots[lot_id]
        trail.append(lot["segments"][:count])
        lot_id, count = lot["parent"], lot["parent_count"]
    return [event for group in reversed(trail) for event in group]


def validate_book(book):
    _fields(book, ("model", "lots", "selected"))
    lots, selected = book["lots"], book["selected"]
    if book["model"] != "storage_lots_v1" or not isinstance(lots, dict) or not isinstance(selected, dict):
        raise ValueError("Invalid storage lot registry")
    for lot_id, lot in lots.items():
        _name(lot_id)
        _fields(lot, ("target", "baseline", "start", "expires", "parent", "parent_count", "segments", "rates", "condition"))
        _name(lot["target"])
        if not isinstance(lot["baseline"], dict) or not lot["baseline"]:
            raise ValueError("Missing storage baseline")
        for key, n in lot["baseline"].items():
            _name(key)
            if type(n) not in (int, float) or not isfinite(n):
                raise ValueError("Invalid storage baseline")
        start = storage_time(lot["start"])
        if lot["expires"] is not None:
            _day(lot["expires"])
        _rates(lot["rates"], lot["baseline"])
        _condition(lot["condition"])
        if not isinstance(lot["segments"], list) or type(lot["parent_count"]) is not int:
            raise ValueError("Invalid storage intervals")
        for event in lot["segments"]:
            _fields(event, ("start", "end", "rates", "condition"))
            if storage_time(event["start"]) != start or storage_time(event["end"]) <= start:
                raise ValueError("Storage intervals must be successive and positive")
            start = storage_time(event["end"])
            _rates(event["rates"], lot["baseline"])
            _condition(event["condition"])
    for lot_id, lot in lots.items():
        parent = lot["parent"]
        n = lot["parent_count"]
        if parent is None:
            if n != 0:
                raise ValueError("Root lot cannot inherit storage intervals")
            continue
        if not isinstance(parent, str) or parent not in lots:
            raise ValueError("Unknown parent lot")
        src = lots[parent]
        if (src["target"] != lot["target"] or src["baseline"] != lot["baseline"] or not 0 <= n <= len(src["segments"])
                or lot["start"] != (src["segments"][n-1]["end"] if n else src["start"])):
            raise ValueError("Storage split does not match its parent checkpoint")
        _prefix(book, lot_id)
    for target, key in selected.items():
        if not isinstance(key, str) or key not in lots or lots[key]["target"] != target:
            raise ValueError("Selected lot belongs to a different target")
    return book


def new_lot(book, lot_id, target, baseline, start, *, parent=None, expires=None):
    if lot_id in book["lots"]:
        raise ValueError("Storage lot ID already exists")
    result = deepcopy(book)
    condition = {"environment": "dark", "temperature_c": 20., "relative_humidity": None}
    lot = dict(target=target, baseline=dict(baseline), start=start, expires=expires, parent=parent,
               parent_count=0, segments=[], rates={}, condition=condition)
    if parent is not None:
        src = result["lots"][parent]
        lot.update(start=last_date(src), baseline=src["baseline"].copy(), rates=deepcopy(src["rates"]),
                   condition=src["condition"].copy(), expires=src["expires"] if expires is None else expires,
                   parent_count=len(src["segments"]))
    else:
        lot["start"] = _stamp(start)
    result["lots"][lot_id] = lot
    result["selected"][target] = lot_id
    return validate_book(result)


def last_date(lot):
    return lot["segments"][-1]["end"] if lot["segments"] else lot["start"]


def recorded_history(book, lot_id):
    return deepcopy(_prefix(book, lot_id))


def record_interval(book, lot_id, start, end):
    lot = book["lots"][lot_id]
    start, end = _stamp(start), _stamp(end)
    event = dict(start=start, end=end, condition=lot["condition"], rates=lot["rates"])
    if event in _prefix(book, lot_id):
        return book
    if start != last_date(lot) or not lot["rates"]:
        raise ValueError("Start at the lot checkpoint and specify at least one component curve")
    result = deepcopy(book)
    result["lots"][lot_id]["segments"].append(deepcopy(event))
    return validate_book(result)


def can_undo_interval(book, lot_id):
    count = len(book["lots"][lot_id]["segments"])
    return count > 0 and not any(child["parent"] == lot_id and child["parent_count"] == count
                                 for child in book["lots"].values())


def undo_interval(book, lot_id):
    if not can_undo_interval(book, lot_id):
        raise ValueError("This interval is inherited by another lot or the lot has no local interval")
    result = deepcopy(book)
    result["lots"][lot_id]["segments"].pop()
    return result


def cumulative_loss(book, lot_id):
    losses = dict.fromkeys(book["lots"][lot_id]["baseline"], 0.)
    for event in _prefix(book, lot_id):
        days = (storage_time(event["end"]) - storage_time(event["start"])).total_seconds() / 86400.
        for key, curve in event["rates"].items():
            losses[key] = advance_dark_loss(losses[key], days, curve["half_life_days"], curve["shape"])
    return losses
