"""Turn raw model text into a JSON object, recording how messy the output was.

Format quirks (markdown fences, surrounding prose) are tolerated but reported,
so evaluators can still flag them as NON_STANDARD_FORMAT.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..reasons import PARSE_ERROR, Issue

_FENCE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.S)


@dataclass
class ParsedResponse:
    data: dict | None
    issue: Issue | None = None
    quirks: list[str] = field(default_factory=list)


def parse_response(text: str) -> ParsedResponse:
    quirks: list[str] = []
    candidate = text.strip()
    fence = _FENCE.search(candidate)
    if fence:
        candidate = fence.group(1).strip()
        quirks.append("markdown_fence")

    start = candidate.find("{")
    if start == -1:
        return ParsedResponse(None, Issue(PARSE_ERROR, "$", "no JSON object found in response"), quirks)
    if start > 0:
        quirks.append("surrounding_prose")
    try:
        obj, end = json.JSONDecoder().raw_decode(candidate[start:])
    except json.JSONDecodeError as exc:
        return ParsedResponse(None, Issue(PARSE_ERROR, "$", f"invalid JSON: {exc.msg}"), quirks)
    if candidate[start + end:].strip() and "surrounding_prose" not in quirks:
        quirks.append("surrounding_prose")
    if not isinstance(obj, dict):
        return ParsedResponse(None, Issue(PARSE_ERROR, "$", "expected a JSON object"), quirks)
    return ParsedResponse(obj, None, quirks)
