"""Format loaders. Each yields RawRow objects and never raises on bad data.

Loader-level problems (unparseable JSON, wrong column count) are attached to the
row as issues so the pipeline can quarantine them with a reason code.
"""
from __future__ import annotations

import csv
import io
import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Iterator

from ..reasons import MALFORMED_ROW, PARSE_ERROR, Issue


@dataclass
class RawRow:
    source: str
    line: int          # file line (CSV/JSONL), sheet row (XLSX) or 1-based record index (JSON)
    data: dict
    issues: list[Issue] = field(default_factory=list)


def _decode(path) -> str:
    # errors="replace" keeps the file loadable; bad bytes become U+FFFD and the
    # pipeline quarantines only the affected rows (ENCODING_ERROR).
    return Path(path).read_bytes().decode("utf-8-sig", errors="replace")


def _coerce_cell(value: str, expected: str | None):
    """CSV cells are text; convert only where the contract says number/integer."""
    if expected not in ("number", "integer") or "_" in value:
        return value
    try:
        num = int(value) if expected == "integer" else float(value)
    except ValueError:
        return value
    if isinstance(num, float) and not math.isfinite(num):
        return value  # reject nan/inf: stays a string, fails as WRONG_TYPE
    return num


def load_csv(path, schema: dict) -> Iterator[RawRow]:
    props = schema.get("properties", {})
    reader = csv.DictReader(io.StringIO(_decode(path), newline=""))
    for row in reader:
        line = reader.line_num
        raw = {str(k): v for k, v in row.items()}
        if None in row or any(v is None for v in row.values()):
            n = len(reader.fieldnames or [])
            yield RawRow(str(path), line, raw, [Issue(MALFORMED_ROW, "$", f"row does not have {n} columns")])
            continue
        data = {}
        for key, value in row.items():
            value = value.strip()
            if value == "":
                continue  # empty cell == absent field
            data[key] = _coerce_cell(value, props.get(key, {}).get("type"))
        yield RawRow(str(path), line, data)


def load_jsonl(path, schema: dict) -> Iterator[RawRow]:
    for n, line in enumerate(_decode(path).split("\n"), start=1):
        line = line.rstrip("\r")
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            yield RawRow(str(path), n, {"raw_line": line}, [Issue(PARSE_ERROR, "$", f"invalid JSON: {exc.msg}")])
            continue
        if not isinstance(obj, dict):
            yield RawRow(str(path), n, {"raw_line": line}, [Issue(PARSE_ERROR, "$", "expected a JSON object per line")])
            continue
        yield RawRow(str(path), n, obj)


def load_json(path, schema: dict) -> Iterator[RawRow]:
    try:
        payload = json.loads(_decode(path))
    except json.JSONDecodeError as exc:
        yield RawRow(str(path), 0, {}, [Issue(PARSE_ERROR, "$", f"invalid JSON: {exc.msg}")])
        return
    if not isinstance(payload, list):
        yield RawRow(str(path), 0, {}, [Issue(PARSE_ERROR, "$", "expected a top-level JSON array of objects")])
        return
    for i, obj in enumerate(payload, start=1):
        if not isinstance(obj, dict):
            yield RawRow(str(path), i, {"raw_value": obj}, [Issue(PARSE_ERROR, "$", "array item is not an object")])
        else:
            yield RawRow(str(path), i, obj)


def load_xlsx(path, schema: dict) -> Iterator[RawRow]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("XLSX support needs openpyxl: pip install openpyxl") from exc
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = wb.worksheets[0].iter_rows(values_only=True)
        header = next(rows, None)
        if header is None:
            return
        names = [str(h).strip() if h is not None else "" for h in header]
        for idx, values in enumerate(rows, start=2):
            data = {}
            for name, value in zip(names, values):
                if not name or value is None:
                    continue
                if isinstance(value, datetime):      # check before date: datetime is a date
                    value = value.date().isoformat()
                elif isinstance(value, date):
                    value = value.isoformat()
                elif isinstance(value, str):
                    value = value.strip()
                    if value == "":
                        continue
                data[name] = value
            if data:
                yield RawRow(str(path), idx, data)
    finally:
        wb.close()


LOADERS: dict[str, Callable[[object, dict], Iterator[RawRow]]] = {
    ".csv": load_csv,
    ".jsonl": load_jsonl,
    ".ndjson": load_jsonl,
    ".json": load_json,
    ".xlsx": load_xlsx,
}
