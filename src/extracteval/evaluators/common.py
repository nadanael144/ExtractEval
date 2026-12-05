"""Shared types for all evaluator layers: the Finding, its validation, and layer outputs.

Every finding is validated against contracts/finding.schema.json when it is built,
so an evaluator cannot emit a non-conforming finding (a bug raises immediately).
"""
from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from decimal import Decimal, InvalidOperation

from ..contracts import load_schema, load_taxonomy
from ..schema import validate_instance

SCHEMA, GROUNDING, FIELD_MATCH, QUALITY_RUBRIC = "schema", "grounding", "field_match", "quality_rubric"
LAYERS = (SCHEMA, GROUNDING, FIELD_MATCH, QUALITY_RUBRIC)

INVOICE_FIELDS = ("invoice_id", "vendor_name", "invoice_date", "due_date",
                  "currency", "subtotal", "tax_amount", "total")
NUMERIC_FIELDS = ("subtotal", "tax_amount", "total")
DATE_FIELDS = ("invoice_date", "due_date")


class FindingError(ValueError):
    """An evaluator tried to emit a finding that violates the contract (a bug)."""


@dataclass(frozen=True)
class Finding:
    record_id: str
    layer: str
    criterion: str
    score: int
    evaluator: str
    evidence: str
    tags: tuple[str, ...] = ()
    field: str | None = None

    def to_dict(self) -> dict:
        out = {"record_id": self.record_id, "layer": self.layer, "criterion": self.criterion,
               "score": self.score, "evaluator": self.evaluator}
        if self.field is not None:
            out["field"] = self.field
        out["evidence"] = self.evidence
        out["tags"] = list(self.tags)
        return out


def allowed_tags(layer: str) -> frozenset[str]:
    """Rubric findings may use review tags only; other layers may also use failure classes."""
    tax = load_taxonomy()
    review = set(tax["review_tags"])
    return frozenset(review if layer == QUALITY_RUBRIC else review | set(tax["failure_classes"]))


def make_finding(record_id: str, layer: str, criterion: str, score: int, evidence: str,
                 tags=(), field: str | None = None, evaluator: str = "rule") -> Finding:
    finding = Finding(record_id, layer, criterion, score, evaluator, evidence,
                      tuple(sorted(set(tags))), field)
    problems = validate_instance(finding.to_dict(), load_schema("finding"))
    if problems:
        raise FindingError(f"finding violates contracts/finding.schema.json: {[p.message for p in problems]}")
    bad = set(finding.tags) - allowed_tags(layer)
    if bad:
        raise FindingError(f"tags not in taxonomy for layer {layer}: {sorted(bad)}")
    if layer == QUALITY_RUBRIC and criterion not in load_taxonomy()["rubric_criteria"]:
        raise FindingError(f"unknown rubric criterion {criterion!r}")
    return finding


def finding_from_dict(data: dict) -> Finding:
    """Rebuild a Finding from JSON (findings.jsonl, imported labels), validating it fully."""
    problems = validate_instance(data, load_schema("finding"))
    if problems:
        raise FindingError(f"not a valid finding: {[f'{p.field}: {p.message}' for p in problems]}")
    return make_finding(data["record_id"], data["layer"], data["criterion"], data["score"], data["evidence"],
                        data["tags"], data.get("field"), data["evaluator"])


@dataclass(frozen=True)
class Skip:
    """A check that could not run (inputs unusable). Reported, never silently dropped."""
    layer: str
    scope: str
    reason: str

    def to_dict(self) -> dict:
        return {"layer": self.layer, "scope": self.scope, "reason": self.reason}


@dataclass
class LayerOutput:
    findings: list[Finding] = dc_field(default_factory=list)
    skipped: list[Skip] = dc_field(default_factory=list)


@dataclass
class EvalInput:
    """Everything an evaluator may look at for one record.

    `gold` is read only by the field-match layer; the other layers must not use it.
    """
    record_id: str
    source_text: str | None = None
    parsed: dict | None = None
    response_error: str | None = None
    parse_error: str | None = None
    format_quirks: list[str] = dc_field(default_factory=list)
    gold: dict | None = None

    @classmethod
    def from_run_row(cls, row: dict, source: dict | None = None) -> "EvalInput":
        """Build from one responses.jsonl row plus its source row (source_text, gold)."""
        source = source or {}
        return cls(
            record_id=row["record_id"], source_text=source.get("source_text"),
            parsed=row.get("parsed"), response_error=row.get("error"),
            parse_error=row.get("parse_error"), format_quirks=list(row.get("format_quirks") or []),
            gold=source.get("gold"),
        )


def to_decimal(value) -> Decimal | None:
    """Number or numeric text ('1,234.50') -> Decimal; anything else (incl. bool) -> None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        try:
            number = Decimal(text)
        except InvalidOperation:
            return None
        return number if number.is_finite() else None
    return None


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def money(value: Decimal) -> str:
    return f"{value:.2f}"
