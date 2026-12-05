"""A deliberately small JSON Schema validator (standard library only).

It supports only the keywords in SUPPORTED_KEYWORDS and fails loudly on
anything else, so a contract can never be silently under-enforced.
Each violation is mapped to a stable reason code. See ADR 0001, D1.
"""
from __future__ import annotations

import re
from datetime import date

from .reasons import (
    ENUM_VIOLATION, INVALID_FORMAT, MISSING_FIELD, OUT_OF_RANGE,
    UNKNOWN_FIELD, WRONG_TYPE, Issue,
)

SUPPORTED_KEYWORDS = frozenset(
    {
        "$schema", "$id", "title", "description", "type", "required",
        "properties", "additionalProperties", "enum", "pattern", "minLength",
        "maxLength", "minimum", "maximum", "format", "items",
    }
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def unsupported_keywords(schema: dict, path: str = "$") -> list[str]:
    """Return paths of schema keywords this validator does not implement."""
    found: list[str] = []
    for key, val in schema.items():
        if key not in SUPPORTED_KEYWORDS:
            found.append(f"{path}.{key}")
        elif key == "properties":
            for name, sub in val.items():
                found += unsupported_keywords(sub, f"{path}.properties.{name}")
        elif key == "items" and isinstance(val, dict):
            found += unsupported_keywords(val, f"{path}.items")
    return found


def _type_ok(value, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    raise ValueError(f"unsupported schema type: {expected!r}")


def _is_iso_date(text: str) -> bool:
    if not _DATE_RE.match(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def validate_instance(instance, schema: dict, path: str = "") -> list[Issue]:
    """Validate instance against schema; return a list of Issues (empty = valid)."""
    where = path or "$"
    expected = schema.get("type")
    if expected and not _type_ok(instance, expected):
        return [Issue(WRONG_TYPE, where, f"expected {expected}, got {type(instance).__name__}")]

    issues: list[Issue] = []
    if "enum" in schema and instance not in schema["enum"]:
        issues.append(Issue(ENUM_VIOLATION, where, f"{instance!r} not in {schema['enum']}"))

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            issues.append(Issue(INVALID_FORMAT, where, f"shorter than {schema['minLength']} characters"))
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            issues.append(Issue(INVALID_FORMAT, where, f"longer than {schema['maxLength']} characters"))
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            issues.append(Issue(INVALID_FORMAT, where, f"does not match pattern {schema['pattern']}"))
        fmt = schema.get("format")
        if fmt == "date":
            if not _is_iso_date(instance):
                issues.append(Issue(INVALID_FORMAT, where, f"{instance!r} is not a valid YYYY-MM-DD date"))
        elif fmt is not None:
            raise ValueError(f"unsupported schema format: {fmt!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            issues.append(Issue(OUT_OF_RANGE, where, f"{instance} is below minimum {schema['minimum']}"))
        if "maximum" in schema and instance > schema["maximum"]:
            issues.append(Issue(OUT_OF_RANGE, where, f"{instance} is above maximum {schema['maximum']}"))

    if isinstance(instance, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in instance:
                issues.append(Issue(MISSING_FIELD, f"{path}.{name}" if path else name, "required field is missing"))
        for key, value in instance.items():
            child = f"{path}.{key}" if path else key
            if key in props:
                issues += validate_instance(value, props[key], child)
            elif schema.get("additionalProperties") is False:
                issues.append(Issue(UNKNOWN_FIELD, child, "field is not in the contract"))

    if isinstance(instance, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(instance):
            issues += validate_instance(item, schema["items"], f"{where}[{i}]")

    return issues
