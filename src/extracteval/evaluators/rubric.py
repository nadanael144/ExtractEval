"""Layer 4: quality rubric. Rule-based 0/1/2 scores for R1-R4 (ADR 0001 D8, ADR 0003).

One finding per criterion per record (the worst check decides the score; the evidence
lists every check that fell short, or what was checked when all passed). Thresholds come
from config/rubric_config.json. Rules read only the parsed output and, for R4, the source
text; never the gold record.

A check whose inputs are structurally unusable (wrong type, non-ISO date) is skipped and
reported, not scored: structure is the schema layer's job and cross-field rules should
not pile noisy secondary findings on a record that is already structurally broken (D4).
A criterion with no runnable check emits no finding.
"""
from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from datetime import date
from decimal import Decimal

from ..contracts import load_schema
from .common import (
    QUALITY_RUBRIC, EvalInput, LayerOutput, Skip, is_number, make_finding, money, to_decimal,
)
from .dates import find_dates_in_text, is_iso_date, parse_date_candidates
from .rubric_config import RubricConfig, load_rubric_config

R1, R2, R3, R4 = ("R1_VALUE_PLAUSIBILITY", "R2_STRUCTURAL_COMPLETENESS",
                  "R3_DOMAIN_CONSISTENCY", "R4_AMBIGUITY_HANDLING")


@dataclass
class Check:
    score: int
    evidence: str
    field: str | None = None
    tags: tuple[str, ...] = ()


@dataclass
class _Criterion:
    checks: list[Check] = dc_field(default_factory=list)
    notes: list[str] = dc_field(default_factory=list)  # skipped sub-checks, shown in evidence


def _iso_date(value) -> date | None:
    return parse_date_candidates(value)[0] if is_iso_date(value) else None


def _pct(rate: Decimal) -> str:
    return f"{(rate * 100):.2f}%"


# ------------------------------------------------------------------ R1


def _r1(parsed: dict, cfg: RubricConfig, crit: _Criterion) -> None:
    inv, due = _iso_date(parsed.get("invoice_date")), _iso_date(parsed.get("due_date"))

    if inv and due:
        terms = (due - inv).days
        lo, hi, cap = (cfg.payment_terms_typical_min_days, cfg.payment_terms_typical_max_days,
                       cfg.payment_terms_possible_max_days)
        if terms < 0:
            crit.notes.append("payment terms not scored: due_date is before invoice_date (see R3)")
        elif lo <= terms <= hi:
            crit.checks.append(Check(2, f"payment terms {terms} days are within the typical {lo}-{hi}.", "due_date"))
        elif terms <= cap:
            crit.checks.append(Check(1, f"due_date is {terms} days after invoice_date; typical terms are {lo}-{hi} days.",
                                     "due_date", ("UNREALISTIC_DATE_RANGE",)))
        else:
            crit.checks.append(Check(0, f"due_date is {terms} days after invoice_date; typical terms are {lo}-{hi} days "
                                        f"and more than {cap} is treated as absurd.", "due_date", ("UNREALISTIC_DATE_RANGE",)))
    else:
        crit.notes.append("payment terms not scored: needs two valid YYYY-MM-DD dates")

    for name, value in (("invoice_date", inv), ("due_date", due)):
        if value is None:
            continue
        if cfg.invoice_year_min <= value.year <= cfg.invoice_year_max:
            crit.checks.append(Check(2, f"{name} year {value.year} is within {cfg.invoice_year_min}-{cfg.invoice_year_max}.", name))
        else:
            crit.checks.append(Check(0, f"{name} {value.isoformat()} is outside the plausible years "
                                        f"{cfg.invoice_year_min}-{cfg.invoice_year_max}.", name, ("IMPLAUSIBLE_VALUE",)))

    sub, tax = parsed.get("subtotal"), parsed.get("tax_amount")
    if is_number(sub):
        subd = to_decimal(sub)
        if subd == 0:
            crit.checks.append(Check(1, "subtotal is 0: a zero-value invoice is unusual.", "subtotal", ("IMPLAUSIBLE_VALUE",)))
        elif subd > cfg.subtotal_typical_max:
            crit.checks.append(Check(1, f"subtotal {money(subd)} is above the typical maximum {money(cfg.subtotal_typical_max)}.",
                                     "subtotal", ("IMPLAUSIBLE_VALUE",)))
        else:
            crit.checks.append(Check(2, f"subtotal {money(subd)} is within the typical range.", "subtotal"))
    else:
        crit.notes.append("subtotal magnitude not scored: subtotal is not a number")

    if is_number(sub) and is_number(tax):
        subd, taxd = to_decimal(sub), to_decimal(tax)
        if subd == 0:
            if taxd == 0:
                crit.checks.append(Check(2, "tax_amount is 0 on a zero subtotal.", "tax_amount"))
            else:
                crit.checks.append(Check(0, f"tax_amount {money(taxd)} on a zero subtotal has no rate.", "tax_amount", ("IMPLAUSIBLE_VALUE",)))
        else:
            rate = taxd / subd
            typical = [r for r in cfg.tax_rates_typical
                       if abs(taxd - (subd * r).quantize(Decimal("0.01"))) <= cfg.tax_rate_amount_tolerance]
            listed = ", ".join(_pct(r) for r in cfg.tax_rates_typical)
            if typical:
                crit.checks.append(Check(2, f"tax rate {_pct(rate)} matches the typical rate {_pct(typical[0])}.", "tax_amount"))
            elif rate <= cfg.tax_rate_possible_max:
                crit.checks.append(Check(1, f"tax rate {_pct(rate)} (tax_amount {money(taxd)} / subtotal {money(subd)}) "
                                            f"is not in the typical set {listed}.", "tax_amount", ("IMPLAUSIBLE_VALUE",)))
            else:
                crit.checks.append(Check(0, f"tax rate {_pct(rate)} (tax_amount {money(taxd)} / subtotal {money(subd)}) "
                                            f"exceeds the possible maximum {_pct(cfg.tax_rate_possible_max)}.", "tax_amount", ("IMPLAUSIBLE_VALUE",)))
    else:
        crit.notes.append("tax rate not scored: subtotal and tax_amount must both be numbers")


# ------------------------------------------------------------------ R2


def _r2(parsed: dict, crit: _Criterion) -> None:
    required = load_schema("record")["required"]
    for name in required:
        if name not in parsed:
            crit.checks.append(Check(0, f"required field {name} is missing.", name, ("INCOMPLETE_STRUCTURE",)))
            continue
        value = parsed[name]
        if value is None or (isinstance(value, str) and not value.strip()):
            crit.checks.append(Check(0, f"required field {name} is present but empty.", name, ("INCOMPLETE_STRUCTURE",)))
    if not crit.checks:
        crit.checks.append(Check(2, f"all {len(required)} required fields are present and non-empty."))
    # Score 1 ("optional part missing") is reserved: the v1 record contract has no optional fields.


# ------------------------------------------------------------------ R3


def _r3(parsed: dict, cfg: RubricConfig, crit: _Criterion) -> None:
    values = [parsed.get(k) for k in ("subtotal", "tax_amount", "total")]
    if all(is_number(v) for v in values):
        sub, tax, total = (to_decimal(v) for v in values)
        expected = sub + tax
        diff = abs(total - expected)
        detail = f"total {money(total)} differs from subtotal {money(sub)} + tax_amount {money(tax)} = {money(expected)}."
        if diff <= cfg.total_tolerance:
            crit.checks.append(Check(2, f"total {money(total)} = subtotal {money(sub)} + tax_amount {money(tax)}.", "total"))
        elif diff <= cfg.total_minor_tolerance:
            crit.checks.append(Check(1, detail, "total", ("INCONSISTENT_TOTALS",)))
        else:
            crit.checks.append(Check(0, detail, "total", ("INCONSISTENT_TOTALS",)))
    else:
        crit.notes.append("total not checked: subtotal, tax_amount and total must all be numbers")

    inv, due = _iso_date(parsed.get("invoice_date")), _iso_date(parsed.get("due_date"))
    if inv and due:
        if due < inv:
            crit.checks.append(Check(0, f"due_date {due.isoformat()} is before invoice_date {inv.isoformat()}.",
                                     "due_date", ("DOMAIN_RULE_VIOLATION",)))
        else:
            crit.checks.append(Check(2, f"due_date {due.isoformat()} is not before invoice_date {inv.isoformat()}.", "due_date"))
    else:
        crit.notes.append("date order not checked: needs two valid YYYY-MM-DD dates")


# ------------------------------------------------------------------ R4


def _r4(parsed: dict, source_text: str | None, crit: _Criterion) -> None:
    for name in ("invoice_date", "due_date"):
        value = parsed.get(name)
        if not isinstance(value, str) or is_iso_date(value):
            continue
        readings = parse_date_candidates(value)
        if len(readings) > 1:
            crit.checks.append(Check(
                0, f"{name} {value!r} could be {readings[0].isoformat()} or {readings[1].isoformat()}; "
                   "the output kept the ambiguous date instead of resolving it.",
                name, ("AMBIGUITY_UNRESOLVED", "NON_STANDARD_FORMAT")))
        elif readings:
            crit.checks.append(Check(
                1, f"{name} {value!r} is unambiguous (reads as {readings[0].isoformat()}) but was not normalised to YYYY-MM-DD.",
                name, ("NON_STANDARD_FORMAT",)))

    if source_text is None:
        crit.notes.append("source ambiguity not checked: no source text")
    else:
        output_dates = {d for n in ("invoice_date", "due_date") if is_iso_date(parsed.get(n))
                        for d in parse_date_candidates(parsed[n])}
        for text, readings in find_dates_in_text(source_text):
            if len(readings) < 2:
                continue
            options = " or ".join(d.isoformat() for d in readings)
            chosen = [d for d in readings if d in output_dates]
            if chosen:
                crit.checks.append(Check(
                    1, f"source date {text!r} is ambiguous ({options}); the output chose {chosen[0].isoformat()} "
                       "without any flag, so the choice has weak support.", None, ("AMBIGUITY_UNRESOLVED",)))
            else:
                crit.checks.append(Check(
                    0, f"source date {text!r} is ambiguous ({options}) and no output date matches either reading.",
                    None, ("EDGE_CASE_MISMATCH",)))

    if not crit.checks:
        where = "the source or the output" if source_text is not None else "the output"
        crit.checks.append(Check(2, f"no ambiguous dates found in {where}, so nothing needed resolving."))


# ------------------------------------------------------------------ assembly


def _finding_from(record_id: str, criterion: str, crit: _Criterion):
    if not crit.checks:
        return None
    worst = min(c.score for c in crit.checks)
    weakest = [c for c in crit.checks if c.score == worst]
    if worst == 2:
        evidence = " ".join(c.evidence for c in crit.checks)
        tags, field = (), None
    else:
        evidence = " ".join(c.evidence for c in crit.checks if c.score < 2)
        tags = tuple(sorted({t for c in crit.checks if c.score < 2 for t in c.tags}))
        field = next((c.field for c in weakest if c.field), None)
    if crit.notes:
        evidence += " Not checked: " + "; ".join(crit.notes) + "."
    return make_finding(record_id, QUALITY_RUBRIC, criterion, worst, evidence, tags, field=field)


def evaluate_rubric(inp: EvalInput, config: RubricConfig | None = None) -> LayerOutput:
    cfg = config or load_rubric_config()
    out = LayerOutput()
    if inp.parsed is None:
        out.skipped.append(Skip(QUALITY_RUBRIC, inp.record_id, "no parsed output"))
        return out
    parsed = inp.parsed
    criteria = {R1: _Criterion(), R2: _Criterion(), R3: _Criterion(), R4: _Criterion()}
    _r1(parsed, cfg, criteria[R1])
    _r2(parsed, criteria[R2])
    _r3(parsed, cfg, criteria[R3])
    _r4(parsed, inp.source_text, criteria[R4])
    for name, crit in criteria.items():
        finding = _finding_from(inp.record_id, name, crit)
        if finding is None:
            out.skipped.append(Skip(QUALITY_RUBRIC, name, "; ".join(crit.notes) or "no runnable check"))
        else:
            out.findings.append(finding)
    return out
