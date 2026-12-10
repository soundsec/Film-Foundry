"""Explicit dark storage of one physical lot. Definitions have no process or stock IDs."""
from dataclasses import dataclass
from math import exp, fsum, isfinite, log


def advance_dark_loss(loss, days, half_life_days, shape=1.):
    """Continue a Weibull retention curve from the existing loss at a change of condition."""
    for name, value in (('loss', loss), ('days', days), ('half_life_days', half_life_days), ('shape', shape)):
        _number(value, name)
    if min(loss, days) < 0 or half_life_days <= 0 or shape <= 0:
        raise ValueError("Invalid storage curve or elapsed time")
    return _advance_half_lives(loss, days / half_life_days, shape)


def _advance_half_lives(loss, elapsed, shape):
    if elapsed == 0:
        return loss
    half = log(2.)
    if not loss:
        result = half * elapsed ** shape
    else:
        # Compare equivalent ages in log space when switching curve shape.
        from math import log1p
        prior = log(loss / half) / shape
        new = log(elapsed)
        total = max(prior, new) + log1p(exp(-abs(prior - new)))
        result = half * exp(shape * total)
    if not isfinite(result):
        raise ValueError("Storage curve exceeds the numerical range")
    return result


def _number(value, name):
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError(f"{name} must be finite")


def _identifier(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} requires a nonempty identifier")


@dataclass(frozen=True)
class StorageCondition:
    """Named enclosure/atmosphere; RH, if used, is at the component."""
    environment: str
    temperature_c: float
    relative_humidity: float | None = None

    def __post_init__(self):
        _identifier(self.environment, "environment")
        _number(self.temperature_c, "temperature_c")
        if self.relative_humidity is not None:
            _number(self.relative_humidity, "relative_humidity")
            if not 0 <= self.relative_humidity <= 1:
                raise ValueError("Relative humidity must lie in [0, 1]")


@dataclass(frozen=True)
class DarkRate:
    condition: StorageCondition
    loss_per_day: float
    basis: str
    source: str

    def __post_init__(self):
        _number(self.loss_per_day, "loss_per_day")
        if self.loss_per_day < 0 or self.basis not in ("design", "analogy", "measured"):
            raise ValueError("Expected a nonnegative rate and a declared evidence basis")
        if not isinstance(self.condition, StorageCondition):
            raise ValueError("A dark rate requires its reference condition")
        _identifier(self.source, "source")


@dataclass(frozen=True)
class Segment:
    days: float
    condition: StorageCondition | None

    def __post_init__(self):
        _number(self.days, "days")
        if self.days < 0 or (self.condition is not None and not isinstance(self.condition, StorageCondition)):
            raise ValueError("Invalid storage interval")


@dataclass(frozen=True)
class Component:
    location: str
    quantity: str
    rates: tuple[DarkRate, ...] = ()
    shape: float = 1.

    def __post_init__(self):
        _identifier(self.location, "location")
        _identifier(self.quantity, "quantity")
        _number(self.shape, "shape")
        if not .1 <= self.shape <= 10.:
            raise ValueError("Storage curve shape must be in [0.1, 10]")
        if not isinstance(self.rates, tuple) or not all(isinstance(r, DarkRate) for r in self.rates):
            raise ValueError("Expected an immutable list of dark rates")
        if len({r.condition for r in self.rates}) != len(self.rates):
            raise ValueError("Conflicting dark rates at one condition")


@dataclass(frozen=True)
class ComponentLoss:
    component: Component
    integrated_loss: float | None
    unresolved_segments: tuple[int, ...]

    @property
    def remaining_fraction(self):
        loss = self.integrated_loss
        return None if loss is None else exp(-loss)


@dataclass(frozen=True)
class StorageProjection:
    lot: str
    stage: str
    history: tuple[Segment, ...]
    losses: tuple[ComponentLoss, ...]


def project_dark_storage(lot, stage, history, components):
    """Evaluate absolute elapsed intervals from the caller's reference stock."""
    _identifier(lot, "lot")
    if stage not in ("unexposed_stock", "stored_solution", "formed_medium"):
        raise ValueError("Unsupported storage stage")
    history = tuple(history)
    if not all(isinstance(s, Segment) for s in history):
        raise ValueError("Expected explicit dark storage intervals")
    losses = []
    seen = set()
    for component in components:
        if not isinstance(component, Component):
            raise ValueError("Expected a component response")
        address = (component.location, component.quantity)
        if address in seen:
            raise ValueError(f"Duplicate storage binding {address}")
        seen.add(address)
        rates = {r.condition: r.loss_per_day for r in component.rates}
        missing = tuple(i for i, s in enumerate(history) if s.days and s.condition not in rates)
        loss = None if missing else fsum(s.days * rates[s.condition] for s in history if s.days)
        if loss is not None and component.shape != 1.:
            loss = _advance_half_lives(0., loss / log(2.), component.shape)
        losses.append(ComponentLoss(component, loss, missing))
    return StorageProjection(lot, stage, history, tuple(losses))
