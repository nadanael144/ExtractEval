"""Failure analysis: turn findings into per-layer, per-field, per-criterion and per-class statistics.

Pure functions over findings; no I/O. Layers are never combined into one number (ADR 0001 D5).
Every count that has a denominator also reports how many records the layer could not evaluate,
so skipped checks (ADR 0003 D4) can never raise a pass rate.
"""
from __future__ import annotations

from collections import defaultdict

from ..contracts import load_taxonomy
from ..evaluators.common import INVOICE_FIELDS, LAYERS, Finding

DETERMINISTIC_LAYERS = ("schema", "grounding", "field_match")
VERDICTS = ("pass", "partial", "fail", "not_evaluated")
UNCLASSIFIED = "UNCLASSIFIED"  # finding below 2 that carries no tag (e.g. a within-tolerance number)
PER_FIELD_LAYERS = ("grounding", "field_match")
DISAGREE_RUBRIC = "RUBRIC_FAILS_DETERMINISTIC_PASSES"
DISAGREE_LABEL = "LABEL_DIFFERS_FROM_RULE"


def _ratio(n: int, total: int) -> float:
    return round(n / total, 4) if total else 0.0


def verdict_of(scores: list[int]) -> str:
    """fail if any finding is 0, else partial if any is 1, else pass; no findings = not evaluated."""
    if not scores:
        return "not_evaluated"
    low = min(scores)
    return "fail" if low == 0 else "partial" if low == 1 else "pass"


def group_by_record(findings: list[Finding]) -> dict[str, list[Finding]]:
    out: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        out[f.record_id].append(f)
    return out


def layer_verdicts(findings: list[Finding], record_ids: list[str]) -> dict[str, dict[str, str]]:
    """record_id -> layer -> verdict."""
    grouped = group_by_record(findings)
    return {rid: {layer: verdict_of([f.score for f in grouped.get(rid, []) if f.layer == layer])
                  for layer in LAYERS} for rid in record_ids}


def layer_results(verdicts: dict[str, dict[str, str]]) -> list[dict]:
    rows = []
    for layer in LAYERS:
        counts = {v: sum(per[layer] == v for per in verdicts.values()) for v in VERDICTS}
        rows.append({"layer": layer, "records": len(verdicts), **counts})
    return rows


def field_results(findings: list[Finding], record_ids: list[str]) -> list[dict]:
    """Per-field score counts for the layers that emit one finding per field."""
    rows = []
    for layer in PER_FIELD_LAYERS:
        for field in INVOICE_FIELDS:
            per_record: dict[str, int] = {}
            for f in findings:
                if f.layer == layer and f.field == field:
                    per_record[f.record_id] = min(per_record.get(f.record_id, 2), f.score)
            counts = {s: sum(v == s for v in per_record.values()) for s in (2, 1, 0)}
            rows.append({"layer": layer, "field": field, "score_2": counts[2], "score_1": counts[1],
                         "score_0": counts[0], "not_evaluated": len(record_ids) - len(per_record)})
    return rows


def rubric_distribution(findings: list[Finding], record_ids: list[str]) -> list[dict]:
    rows = []
    for criterion in sorted(load_taxonomy()["rubric_criteria"]):
        per_record: dict[str, int] = {}
        for f in findings:
            if f.layer == "quality_rubric" and f.criterion == criterion:
                per_record[f.record_id] = min(per_record.get(f.record_id, 2), f.score)
        counts = {s: sum(v == s for v in per_record.values()) for s in (2, 1, 0)}
        rows.append({"criterion": criterion, "score_2": counts[2], "score_1": counts[1], "score_0": counts[0],
                     "not_evaluated": len(record_ids) - len(per_record)})
    return rows


def failure_classes_of(tag_list, taxonomy: dict | None = None) -> set[str]:
    """Failure classes a finding belongs to: a failure-class tag is itself, a review tag maps via the taxonomy."""
    tax = taxonomy or load_taxonomy()
    classes = set()
    for tag in tag_list:
        if tag in tax["failure_classes"]:
            classes.add(tag)
        elif tag in tax["review_tags"]:
            classes.add(tax["review_tags"][tag])
        else:
            raise ValueError(f"tag {tag!r} is in neither failure_classes nor review_tags")
    return classes or {UNCLASSIFIED}


def _example(f: Finding) -> dict:
    out = {"record_id": f.record_id, "layer": f.layer, "criterion": f.criterion, "score": f.score, "evidence": f.evidence}
    if f.field:
        out["field"] = f.field
    return out


def _sort_key(f: Finding):
    return (f.score, f.record_id, LAYERS.index(f.layer), f.criterion, f.field or "")


def failure_class_counts(findings: list[Finding]) -> list[dict]:
    """ADR 0001 D7: counts per named failure class, most-affected first.

    A finding counts once per class it maps to. One defect can surface in several layers
    (a wrong total is flagged by grounding, field match and the rubric), so `records` is the
    number to rank by and the per-layer breakdown shows where it was seen.
    """
    tax = load_taxonomy()
    by_class: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        if f.score < 2:
            for cls in failure_classes_of(f.tags, tax):
                by_class[cls].append(f)
    rows = []
    for cls, items in by_class.items():
        layers = [{"layer": l, "findings": sum(f.layer == l for f in items)} for l in LAYERS if any(f.layer == l for f in items)]
        rows.append({"failure_class": cls, "records": len({f.record_id for f in items}), "findings": len(items),
                     "layers": layers, "example": _example(min(items, key=_sort_key))})
    return sorted(rows, key=lambda r: (-r["records"], -r["findings"], r["failure_class"]))


def tag_counts(findings: list[Finding]) -> list[dict]:
    tax = load_taxonomy()
    by_tag: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        if f.score < 2:
            for tag in f.tags:
                by_tag[tag].append(f)
    rows = [{"tag": tag, "failure_class": next(iter(failure_classes_of([tag], tax))),
             "records": len({f.record_id for f in items}), "findings": len(items)} for tag, items in by_tag.items()]
    return sorted(rows, key=lambda r: (-r["records"], -r["findings"], r["tag"]))


def rubric_vs_deterministic(findings: list[Finding], verdicts: dict[str, dict[str, str]]) -> list[dict]:
    """ADR 0001 D8: records that pass every deterministic layer but score below 2 on the rubric."""
    out = []
    for rid, per in verdicts.items():
        if all(per[layer] == "pass" for layer in DETERMINISTIC_LAYERS):
            for f in sorted((f for f in findings if f.record_id == rid and f.layer == "quality_rubric" and f.score < 2),
                            key=_sort_key):
                out.append({"record_id": rid, "kind": DISAGREE_RUBRIC, "criterion": f.criterion,
                            "rule_score": f.score, "rule_evidence": f.evidence})
    return out


def worst_examples(findings: list[Finding], verdicts: dict[str, dict[str, str]], top: int) -> list[dict]:
    """Records ordered for reading: most score-0 findings, then most failing layers, then most score-1.

    Score-0 findings come first because an unusable response fails every field and so belongs at
    the top, even though the layers that needed parsed output were then not evaluated rather than
    failed. This is a sort order for a reader, not a score; nothing is blended across layers.
    """
    grouped = group_by_record(findings)
    rows = []
    for rid, per in verdicts.items():
        low = [f for f in grouped.get(rid, []) if f.score < 2]
        if low:
            rows.append({"record_id": rid, "failing_layers": [l for l in LAYERS if per[l] == "fail"],
                         "findings_score_0": sum(f.score == 0 for f in low),
                         "findings_score_1": sum(f.score == 1 for f in low)})
    rows.sort(key=lambda r: (-r["findings_score_0"], -len(r["failing_layers"]), -r["findings_score_1"], r["record_id"]))
    return rows[:top]
