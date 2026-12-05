"""Layer 2: grounding. Can each extracted value be found in the source text?

A value is grounded if it matches the source literally, then after a lossless
canonicalisation (date and number formats), then after lossy text normalisation
(case, spacing, punctuation; scores 1). Ungrounded values are likely hallucinations.

Fields listed in `derived_fields` are not expected in the source; they are checked
by rule instead (ADR 0001 D6). Today only `total` has a rule: subtotal + tax_amount.

Known limits: a value is matched anywhere in the document, not by role (a due date
equal to the invoice date still grounds); money is matched only in two-decimal form
(`1234.50`, `1,234.50`), as the synthetic layouts print it.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher

from .common import (
    DATE_FIELDS, GROUNDING, INVOICE_FIELDS, NUMERIC_FIELDS, EvalInput, LayerOutput, Skip,
    make_finding, money, to_decimal,
)
from .dates import find_dates_in_text, parse_date_candidates

CRITERION = "VALUE_IN_SOURCE"
TEXT_FIELDS = ("invoice_id", "vendor_name", "currency")
_MONEY_IN_TEXT = re.compile(r"(?<![\w.\-])(\d{1,3}(?:,\d{3})+|\d+)\.(\d{2})(?![\w])")
_NORMALIZE_DROP = re.compile(r"[^\w\s]")


def _norm_text(text: str) -> str:
    return " ".join(_NORMALIZE_DROP.sub(" ", text).casefold().split())


def _source_money(source: str) -> set[Decimal]:
    return {Decimal(m.group(1).replace(",", "") + "." + m.group(2)) for m in _MONEY_IN_TEXT.finditer(source)}


def _closest_span(value: str, source: str) -> str | None:
    match = SequenceMatcher(None, value, source, autojunk=False).find_longest_match(0, len(value), 0, len(source))
    return source[match.b: match.b + match.size].strip() if match.size >= 3 else None


def _check_text(value: str, source: str) -> tuple[int, str, list[str]]:
    if value and value in source:
        return 2, f"{value!r} appears verbatim in the source text.", []
    if _norm_text(value) and _norm_text(value) in _norm_text(source):
        return 1, f"{value!r} matches the source only after case/spacing/punctuation normalisation.", []
    span = _closest_span(value, source)
    hint = f" (longest matching span: {span!r})" if span else ""
    return 0, f"{value!r} does not appear in the source text{hint}.", ["UNSUPPORTED_INFERENCE"]


def _check_money(value: Decimal, source: str) -> tuple[int, str, list[str]]:
    if value in _source_money(source):
        return 2, f"amount {money(value)} appears in the source text.", []
    return 0, f"amount {money(value)} does not appear in the source text.", ["UNSUPPORTED_INFERENCE"]


def _check_date(value: str, source: str) -> tuple[int, str, list[str]]:
    candidates = parse_date_candidates(value)
    if not candidates:
        return 0, f"{value!r} is not a readable date, so it cannot be located in the source text.", ["UNSUPPORTED_INFERENCE"]
    source_dates: set[date] = {d for _, cands in find_dates_in_text(source) for d in cands}
    hit = [d for d in candidates if d in source_dates]
    if hit:
        how = "verbatim" if value in source else "after date-format normalisation"
        return 2, f"date {value!r} (reads as {hit[0].isoformat()}) appears in the source text {how}.", []
    return 0, f"date {value!r} does not appear in the source text under any reading.", ["UNSUPPORTED_INFERENCE"]


def _check_derived_total(parsed: dict, tolerance: Decimal) -> tuple[int, str, list[str]] | None:
    sub, tax, total = (to_decimal(parsed.get(k)) for k in ("subtotal", "tax_amount", "total"))
    if sub is None or tax is None or total is None:
        return None
    expected = sub + tax
    if abs(total - expected) <= tolerance:
        return 2, f"derived field: total {money(total)} = subtotal {money(sub)} + tax_amount {money(tax)} (checked by rule).", []
    return 0, (f"derived field: total {money(total)} differs from subtotal {money(sub)} + "
               f"tax_amount {money(tax)} = {money(expected)} (checked by rule)."), ["UNSUPPORTED_INFERENCE"]


def evaluate_grounding(inp: EvalInput, derived_fields: frozenset[str] = frozenset(),
                       derived_tolerance: Decimal = Decimal("0.01")) -> LayerOutput:
    out = LayerOutput()
    rid = inp.record_id
    if inp.parsed is None:
        out.skipped.append(Skip(GROUNDING, rid, "no parsed output"))
        return out
    if inp.source_text is None:
        out.skipped.append(Skip(GROUNDING, rid, "no source text available"))
        return out

    for field in INVOICE_FIELDS:
        if field not in inp.parsed:
            out.skipped.append(Skip(GROUNDING, field, "field absent from output (reported by schema layer)"))
            continue
        value = inp.parsed[field]
        if field in derived_fields:
            if field != "total":
                raise ValueError(f"no derived-field rule for {field!r}")
            verdict = _check_derived_total(inp.parsed, derived_tolerance)
            if verdict is None:
                out.skipped.append(Skip(GROUNDING, field, "derived rule needs numeric subtotal and tax_amount"))
                continue
        elif field in TEXT_FIELDS or field in DATE_FIELDS:
            if not isinstance(value, str):
                out.skipped.append(Skip(GROUNDING, field, "value is not text (reported by schema layer)"))
                continue
            verdict = (_check_date(value, inp.source_text) if field in DATE_FIELDS
                       else _check_text(value, inp.source_text))
        else:  # numeric
            number = to_decimal(value)
            if number is None:
                out.skipped.append(Skip(GROUNDING, field, "value is not a number (reported by schema layer)"))
                continue
            verdict = _check_money(number, inp.source_text)
        score, evidence, tags = verdict
        out.findings.append(make_finding(rid, GROUNDING, CRITERION, score, evidence, tags, field=field))
    return out
