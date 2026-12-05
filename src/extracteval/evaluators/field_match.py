"""Layer 3: field match. Does each extracted field equal the gold record's value?

Per gold field: 2 = equal, 1 = same value but not in canonical form (normalised
comparison or numeric tolerance), 0 = different, missing or unusable.
Dates are never guessed: a day/month-ambiguous string is not credited even if one
reading happens to equal the gold date.

The taxonomy has no generic "wrong value" class, so mismatches use the nearest
class: HALLUCINATED_VALUE, or INCONSISTENT_RECORD when the record's own arithmetic
fails. See ADR 0003.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from ..checks import TOTAL_TOLERANCE
from .common import (
    DATE_FIELDS, FIELD_MATCH, INVOICE_FIELDS, NUMERIC_FIELDS, EvalInput, LayerOutput, Skip,
    is_number, make_finding, money, to_decimal,
)
from .dates import parse_date_candidates

CRITERION = "FIELD_VALUE_MATCH"
NUMERIC_TOLERANCE = Decimal(str(TOTAL_TOLERANCE))  # same 0.01 as ingestion


def _cents(value: Decimal) -> Decimal:
    """Money is compared at cent precision, so float noise (0.1 + 0.2) is not a mismatch."""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _internally_inconsistent(parsed: dict) -> bool:
    values = [parsed.get(k) for k in ("subtotal", "tax_amount", "total")]
    if not all(is_number(v) for v in values):
        return False
    sub, tax, total = (to_decimal(v) for v in values)
    return abs(total - (sub + tax)) > NUMERIC_TOLERANCE


def _compare_text(field: str, value, gold: str) -> tuple[int, str, list[str]]:
    if not isinstance(value, str):
        return 0, f"expected text {gold!r}, got {type(value).__name__} {value!r}.", ["WRONG_TYPE"]
    if value == gold:
        return 2, f"{value!r} equals gold.", []
    if _norm(value) == _norm(gold):
        return 1, f"{value!r} equals gold {gold!r} only after case/whitespace normalisation.", ["FORMAT_ERROR"]
    return 0, f"{value!r} differs from gold {gold!r}.", ["HALLUCINATED_VALUE"]


def _compare_number(parsed: dict, field: str, value, gold) -> tuple[int, str, list[str]]:
    gold_n = to_decimal(gold)
    number = to_decimal(value)
    if number is None:
        return 0, f"expected number {money(gold_n)}, got {value!r}.", ["WRONG_TYPE"]
    if isinstance(value, str):  # numeric text: right value, wrong type
        if _cents(number) == _cents(gold_n):
            return 1, f"{value!r} is text but equals gold {money(gold_n)} numerically.", ["WRONG_TYPE"]
        return 0, f"{value!r} is text and differs from gold {money(gold_n)}.", ["WRONG_TYPE"]
    diff = abs(_cents(number) - _cents(gold_n))
    if diff == 0:
        return 2, f"{money(number)} equals gold.", []
    if diff <= NUMERIC_TOLERANCE:
        return 1, f"{money(number)} differs from gold {money(gold_n)} by {money(diff)}, within tolerance {NUMERIC_TOLERANCE}.", []
    tag = "INCONSISTENT_RECORD" if _internally_inconsistent(parsed) else "HALLUCINATED_VALUE"
    return 0, f"{money(number)} differs from gold {money(gold_n)} by {money(diff)}.", [tag]


def _compare_date(value, gold: str) -> tuple[int, str, list[str]]:
    if not isinstance(value, str):
        return 0, f"expected date {gold!r}, got {type(value).__name__} {value!r}.", ["WRONG_TYPE"]
    if value == gold:
        return 2, f"{value!r} equals gold.", []
    candidates = parse_date_candidates(value)
    gold_dates = parse_date_candidates(gold)
    if len(candidates) == 1 and candidates == gold_dates:
        return 1, f"{value!r} reads as gold {gold!r} but is not in YYYY-MM-DD form.", ["FORMAT_ERROR"]
    if len(candidates) > 1 and gold_dates and gold_dates[0] in candidates:
        return 0, (f"{value!r} is ambiguous ({' or '.join(d.isoformat() for d in candidates)}); "
                   f"not credited even though one reading equals gold {gold!r}."), ["FORMAT_ERROR", "AMBIGUITY_UNRESOLVED"]
    return 0, f"{value!r} differs from gold {gold!r}.", ["HALLUCINATED_VALUE"]


def evaluate_field_match(inp: EvalInput) -> LayerOutput:
    out = LayerOutput()
    rid = inp.record_id
    if inp.gold is None:
        out.skipped.append(Skip(FIELD_MATCH, rid, "no gold record available"))
        return out

    for field in INVOICE_FIELDS:
        if field not in inp.gold:
            out.skipped.append(Skip(FIELD_MATCH, field, "field absent from gold record"))
            continue
        if inp.parsed is None:
            if inp.response_error:
                evidence, tags = f"no response, so gold value {inp.gold[field]!r} was not extracted ({inp.response_error}).", ["MISSING_FIELD"]
            else:
                evidence, tags = f"no usable output, so gold value {inp.gold[field]!r} was not extracted ({inp.parse_error}).", ["FORMAT_ERROR"]
            out.findings.append(make_finding(rid, FIELD_MATCH, CRITERION, 0, evidence, tags, field=field))
            continue
        if field not in inp.parsed:
            out.findings.append(make_finding(
                rid, FIELD_MATCH, CRITERION, 0, f"field is missing; gold is {inp.gold[field]!r}.",
                ["MISSING_FIELD"], field=field))
            continue
        value, gold = inp.parsed[field], inp.gold[field]
        if field in NUMERIC_FIELDS:
            score, evidence, tags = _compare_number(inp.parsed, field, value, gold)
        elif field in DATE_FIELDS:
            score, evidence, tags = _compare_date(value, gold)
        else:
            score, evidence, tags = _compare_text(field, value, gold)
        out.findings.append(make_finding(rid, FIELD_MATCH, CRITERION, score, evidence, tags, field=field))
    return out
