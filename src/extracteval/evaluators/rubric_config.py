"""Load and validate config/rubric_config.json (plausibility thresholds, ADR 0001 D8).

The file documents every threshold with a rationale. Loading fails loudly if a
threshold is missing, undocumented, unknown, of the wrong type or inconsistent,
so a typo can never silently change what the rubric accepts.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from ..contracts import ROOT

DEFAULT_CONFIG_PATH = ROOT / "config" / "rubric_config.json"

_NUMBER_KEYS = (
    "payment_terms_typical_min_days", "payment_terms_typical_max_days",
    "payment_terms_possible_max_days", "tax_rate_possible_max", "tax_rate_amount_tolerance",
    "subtotal_typical_max", "total_tolerance", "total_minor_tolerance",
    "invoice_year_min", "invoice_year_max",
)
_LIST_KEYS = ("tax_rates_typical",)
REQUIRED_KEYS = frozenset(_NUMBER_KEYS + _LIST_KEYS)


class RubricConfigError(ValueError):
    """The rubric config file is missing, incomplete or inconsistent."""


@dataclass(frozen=True)
class RubricConfig:
    payment_terms_typical_min_days: int
    payment_terms_typical_max_days: int
    payment_terms_possible_max_days: int
    tax_rates_typical: tuple[Decimal, ...]
    tax_rate_possible_max: Decimal
    tax_rate_amount_tolerance: Decimal
    subtotal_typical_max: Decimal
    total_tolerance: Decimal
    total_minor_tolerance: Decimal
    invoice_year_min: int
    invoice_year_max: int
    version: int = 1
    source: str = ""


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _dec(value) -> Decimal:
    return Decimal(str(value))


def parse_rubric_config(raw: dict, source: str = "<memory>") -> RubricConfig:
    thresholds = raw.get("thresholds")
    if not isinstance(thresholds, dict):
        raise RubricConfigError(f"{source}: 'thresholds' object is missing")
    missing = REQUIRED_KEYS - set(thresholds)
    unknown = set(thresholds) - REQUIRED_KEYS
    if missing:
        raise RubricConfigError(f"{source}: missing thresholds: {sorted(missing)}")
    if unknown:
        raise RubricConfigError(f"{source}: unknown thresholds: {sorted(unknown)}")

    values = {}
    for name, entry in thresholds.items():
        if not isinstance(entry, dict) or "value" not in entry:
            raise RubricConfigError(f"{source}: threshold {name!r} must be an object with a 'value'")
        rationale = entry.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            raise RubricConfigError(f"{source}: threshold {name!r} has no rationale (every threshold must be documented)")
        values[name] = entry["value"]

    for key in _NUMBER_KEYS:
        if not _is_number(values[key]) or values[key] < 0:
            raise RubricConfigError(f"{source}: {key} must be a non-negative number")
    rates = values["tax_rates_typical"]
    if not isinstance(rates, list) or not rates or not all(_is_number(r) and 0 <= r <= 1 for r in rates):
        raise RubricConfigError(f"{source}: tax_rates_typical must be a non-empty list of fractions in [0, 1]")

    if not (values["payment_terms_typical_min_days"] <= values["payment_terms_typical_max_days"]
            <= values["payment_terms_possible_max_days"]):
        raise RubricConfigError(f"{source}: payment term thresholds must satisfy min <= typical max <= possible max")
    if values["total_tolerance"] > values["total_minor_tolerance"]:
        raise RubricConfigError(f"{source}: total_tolerance must not exceed total_minor_tolerance")
    if values["invoice_year_min"] > values["invoice_year_max"]:
        raise RubricConfigError(f"{source}: invoice_year_min must not exceed invoice_year_max")
    if max(rates) > values["tax_rate_possible_max"]:
        raise RubricConfigError(f"{source}: a typical tax rate exceeds tax_rate_possible_max")

    return RubricConfig(
        payment_terms_typical_min_days=int(values["payment_terms_typical_min_days"]),
        payment_terms_typical_max_days=int(values["payment_terms_typical_max_days"]),
        payment_terms_possible_max_days=int(values["payment_terms_possible_max_days"]),
        tax_rates_typical=tuple(_dec(r) for r in rates),
        tax_rate_possible_max=_dec(values["tax_rate_possible_max"]),
        tax_rate_amount_tolerance=_dec(values["tax_rate_amount_tolerance"]),
        subtotal_typical_max=_dec(values["subtotal_typical_max"]),
        total_tolerance=_dec(values["total_tolerance"]),
        total_minor_tolerance=_dec(values["total_minor_tolerance"]),
        invoice_year_min=int(values["invoice_year_min"]),
        invoice_year_max=int(values["invoice_year_max"]),
        version=int(raw.get("version", 1)),
        source=source,
    )


def _display_path(path: Path) -> str:
    """Repo-relative POSIX path when inside the repo, so outputs do not embed machine paths."""
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def load_rubric_config(path=None) -> RubricConfig:
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RubricConfigError(f"rubric config not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise RubricConfigError(f"{path}: invalid JSON: {exc.msg}") from exc
    return parse_rubric_config(raw, _display_path(path))
