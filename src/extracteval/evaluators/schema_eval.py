"""Layer 1: schema. Is the output parseable and does it satisfy contracts/record.schema.json?

Structure only: cross-field business rules are not run here (ADR 0001 D4); the
quality rubric covers them. Reuses the in-repo validator, so reason codes are shared
with ingestion and mapped to failure classes below.
"""
from __future__ import annotations

from .. import reasons as R
from ..contracts import load_schema
from ..schema import validate_instance
from .common import SCHEMA, EvalInput, LayerOutput, Skip, make_finding

PARSEABLE = "RESPONSE_PARSEABLE"
VALID = "SCHEMA_VALID"

# Validator reason code -> failure class (contracts/taxonomy.json).
CODE_TO_FAILURE_CLASS = {
    R.MISSING_FIELD: "MISSING_FIELD",
    R.WRONG_TYPE: "WRONG_TYPE",
    R.INVALID_FORMAT: "FORMAT_ERROR",
    R.ENUM_VIOLATION: "FORMAT_ERROR",
    R.OUT_OF_RANGE: "IMPLAUSIBLE_VALUE",
    R.UNKNOWN_FIELD: "HALLUCINATED_VALUE",
}


def evaluate_schema(inp: EvalInput) -> LayerOutput:
    out = LayerOutput()
    rid = inp.record_id

    # Stage 1: did we get parseable JSON at all?
    if inp.response_error:
        out.findings.append(make_finding(
            rid, SCHEMA, PARSEABLE, 0, f"no response: {inp.response_error}", ["MISSING_FIELD"]))
    elif inp.parse_error or inp.parsed is None:
        out.findings.append(make_finding(
            rid, SCHEMA, PARSEABLE, 0,
            f"response is not usable JSON: {inp.parse_error or 'no parsed object'}", ["FORMAT_ERROR"]))
    elif inp.format_quirks:
        out.findings.append(make_finding(
            rid, SCHEMA, PARSEABLE, 1,
            "JSON was recovered but the response was not bare JSON: " + ", ".join(inp.format_quirks) + ".",
            ["NON_STANDARD_FORMAT"]))
    else:
        out.findings.append(make_finding(rid, SCHEMA, PARSEABLE, 2, "response is bare, parseable JSON."))

    # Stage 2: does the parsed object satisfy the record contract?
    if inp.parsed is None:
        out.skipped.append(Skip(SCHEMA, rid, f"{VALID} not run: no parsed output"))
        return out
    issues = validate_instance(inp.parsed, load_schema("record"))
    if not issues:
        out.findings.append(make_finding(rid, SCHEMA, VALID, 2, "parsed output satisfies record.schema.json."))
    for issue in issues:
        out.findings.append(make_finding(
            rid, SCHEMA, VALID, 0, f"{issue.code}: {issue.message}.",
            [CODE_TO_FAILURE_CLASS[issue.code]], field=issue.field))
    return out
