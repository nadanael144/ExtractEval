"""Record validation: contract (schema) checks, then cross-field business rules.

Business rules run only when the record is structurally valid, so one bad field
does not produce a cascade of noisy secondary findings.
"""
from __future__ import annotations

from datetime import date

from .contracts import load_schema
from .reasons import BUSINESS_RULE_DATE_ORDER, BUSINESS_RULE_TOTAL_MISMATCH, Issue
from .schema import validate_instance

TOTAL_TOLERANCE = 0.01  # float money in M1; see docs/spec/data-contracts.md


def check_business_rules(record: dict) -> list[Issue]:
    issues: list[Issue] = []
    expected_total = record["subtotal"] + record["tax_amount"]
    if round(abs(record["total"] - expected_total), 2) > TOTAL_TOLERANCE:
        issues.append(
            Issue(
                BUSINESS_RULE_TOTAL_MISMATCH, "total",
                f"total {record['total']:.2f} != subtotal + tax_amount ({expected_total:.2f})",
            )
        )
    if date.fromisoformat(record["due_date"]) < date.fromisoformat(record["invoice_date"]):
        issues.append(
            Issue(
                BUSINESS_RULE_DATE_ORDER, "due_date",
                f"due_date {record['due_date']} is before invoice_date {record['invoice_date']}",
            )
        )
    return issues


def validate_record(record: dict, schema: dict | None = None) -> list[Issue]:
    schema = schema or load_schema("record")
    issues = validate_instance(record, schema)
    if issues:
        return issues
    return check_business_rules(record)
