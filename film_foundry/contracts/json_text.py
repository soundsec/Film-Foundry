"""Strict JSON parsing shared by desktop files and portable text codecs."""
import json
from math import isfinite
from typing import Any


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Non-standard JSON numeric constant '{value}' is not allowed.")


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key, value in pairs:
        if key in payload:
            raise ValueError(f"Duplicate JSON key '{key}' is not allowed.")
        payload[key] = value
    return payload


def _finite_float(text: str) -> float:
    number = float(text)
    if not isfinite(number):
        raise ValueError(f"Non-finite JSON number: {text}")
    return number


def strict_json_loads(text: str) -> Any:
    """Parse standards-compliant JSON and reject duplicate object keys."""
    try:
        return json.loads(text, parse_float=_finite_float, parse_constant=_reject_json_constant,
                          object_pairs_hook=_reject_duplicate_json_keys)
    except RecursionError as exc:
        raise ValueError("JSON nesting is too deep") from exc
