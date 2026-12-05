"""Ingestion pipeline: load -> validate -> accept or quarantine (never crash)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..contracts import load_schema
from ..models import InvoiceRecord
from ..reasons import DUPLICATE_ID, ENCODING_ERROR, Issue
from ..checks import validate_record
from .loaders import LOADERS


@dataclass
class QuarantineEntry:
    source: str
    line: int
    issues: list[Issue]
    raw: dict

    @property
    def reason_codes(self) -> list[str]:
        return sorted({i.code for i in self.issues})

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "reason_codes": self.reason_codes,
            "issues": [i.to_dict() for i in self.issues],
            "raw": self.raw,
        }


@dataclass
class IngestResult:
    accepted: list[InvoiceRecord] = field(default_factory=list)
    quarantined: list[QuarantineEntry] = field(default_factory=list)
    total_rows: int = 0
    sources: list[str] = field(default_factory=list)

    @property
    def quarantine_rate(self) -> float:
        return len(self.quarantined) / self.total_rows if self.total_rows else 0.0


def _encoding_issues(data: dict) -> list[Issue]:
    return [
        Issue(ENCODING_ERROR, key, "contains U+FFFD: source bytes were not valid UTF-8")
        for key, value in data.items()
        if isinstance(value, str) and "\ufffd" in value
    ]


def ingest_paths(paths, schema: dict | None = None) -> IngestResult:
    """Ingest one or more files. Duplicate IDs are detected across all of them."""
    schema = schema or load_schema("record")
    result = IngestResult()
    seen: dict[str, str] = {}  # invoice_id -> "file:line" of the ACCEPTED row

    for path in paths:
        suffix = Path(path).suffix.lower()
        if suffix not in LOADERS:
            raise ValueError(f"unsupported file type {suffix!r} for {path}")
        result.sources.append(str(path))

        for row in LOADERS[suffix](path, schema):
            result.total_rows += 1
            issues = list(row.issues) + _encoding_issues(row.data)
            if not row.issues:  # loader problems mean there is nothing sensible to validate
                issues += validate_record(row.data, schema)

            rid = row.data.get("invoice_id")
            if isinstance(rid, str) and rid in seen:
                issues.append(Issue(DUPLICATE_ID, "invoice_id", f"already accepted at {seen[rid]}"))

            if issues:
                result.quarantined.append(QuarantineEntry(row.source, row.line, issues, row.data))
            else:
                seen[rid] = f"{row.source}:{row.line}"
                result.accepted.append(InvoiceRecord.from_dict(row.data))
    return result
