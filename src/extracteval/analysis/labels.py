"""Import human/LLM rubric labels, compare them with the rule scores, measure agreement.

ADR 0001 D8: labels use the same shape as every other finding (contracts/finding.schema.json),
so they are validated by the same contract. One file = one labeler (named after the file).
No labels are bundled with the repository: the agreement section stays empty until a real
double-labelled sample is imported.
"""
from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field as dc_field
from itertools import combinations
from pathlib import Path

from ..contracts import load_taxonomy
from ..evaluators.common import Finding, FindingError, finding_from_dict
from .stats import DISAGREE_LABEL

LABEL_EVALUATORS = ("human", "llm")
SMALL_SAMPLE = 30  # below this, kappa is only indicative
SCORES = (0, 1, 2)


class LabelError(ValueError):
    """A labels file is not a valid set of rubric labels."""


@dataclass
class Labeler:
    name: str
    evaluator: str
    items: dict[tuple[str, str], Finding] = dc_field(default_factory=dict)


def load_labels(path) -> Labeler:
    path = Path(path)
    try:
        lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    except FileNotFoundError as exc:
        raise LabelError(f"labels file not found: {path}") from exc
    criteria = set(load_taxonomy()["rubric_criteria"])
    labeler = Labeler(path.stem, "")
    for n, line in enumerate(lines, 1):
        where = f"{path.name} line {n}"
        try:
            finding = finding_from_dict(json.loads(line))
        except (json.JSONDecodeError, FindingError) as exc:
            raise LabelError(f"{where}: {exc}") from exc
        if finding.layer != "quality_rubric" or finding.criterion not in criteria:
            raise LabelError(f"{where}: labels must be quality_rubric findings for one of {sorted(criteria)}")
        if finding.evaluator not in LABEL_EVALUATORS:
            raise LabelError(f"{where}: evaluator must be one of {LABEL_EVALUATORS}, got {finding.evaluator!r}")
        if labeler.evaluator and finding.evaluator != labeler.evaluator:
            raise LabelError(f"{where}: one file must come from one labeler type (saw {labeler.evaluator} and {finding.evaluator})")
        labeler.evaluator = finding.evaluator
        key = (finding.record_id, finding.criterion)
        if key in labeler.items:
            raise LabelError(f"{where}: duplicate label for {key[0]} / {key[1]}")
        labeler.items[key] = finding
    if not labeler.items:
        raise LabelError(f"{path.name}: no labels found")
    return labeler


def check_labels_cover_known_records(labeler: Labeler, record_ids) -> None:
    unknown = sorted({rid for rid, _ in labeler.items} - set(record_ids))
    if unknown:
        raise LabelError(f"{labeler.name}: labels for records that were not evaluated: {unknown}")


# ---------------------------------------------------------------- agreement


def _confusion(pairs: list[tuple[int, int]]) -> list[list[int]]:
    matrix = [[0] * 3 for _ in SCORES]
    for a, b in pairs:
        matrix[a][b] += 1
    return matrix


def cohen_kappa(matrix: list[list[int]], weighted: bool = False) -> float | None:
    """Cohen's kappa for ordinal 0/1/2 scores; weighted=True uses quadratic weights.

    Returns None when undefined: no items, or both raters gave one identical score to every item
    (chance agreement is then total). A single constant rater against a varying one gives 0.0.
    """
    n = sum(map(sum, matrix))
    if n == 0:
        return None
    rows = [sum(matrix[i]) for i in SCORES]
    cols = [sum(matrix[i][j] for i in SCORES) for j in SCORES]
    if weighted:
        d = lambda i, j: ((i - j) / 2) ** 2
        observed = sum(d(i, j) * matrix[i][j] for i in SCORES for j in SCORES) / n
        expected = sum(d(i, j) * rows[i] * cols[j] for i in SCORES for j in SCORES) / (n * n)
        return None if expected == 0 else 1 - observed / expected
    po = sum(matrix[i][i] for i in SCORES) / n
    pe = sum(rows[i] * cols[i] for i in SCORES) / (n * n)
    return None if math.isclose(pe, 1.0) else (po - pe) / (1 - pe)


def compare(a_name: str, a_scores: dict, b_name: str, b_scores: dict) -> dict:
    """Agreement between two raters over the (record, criterion) items both scored."""
    shared = sorted(set(a_scores) & set(b_scores))
    pairs = [(a_scores[k], b_scores[k]) for k in shared]
    matrix = _confusion(pairs)
    kappa, wkappa = cohen_kappa(matrix), cohen_kappa(matrix, weighted=True)
    notes = []
    if not shared:
        notes.append("no items scored by both raters")
    elif len(shared) < SMALL_SAMPLE:
        notes.append(f"only {len(shared)} shared items (fewer than {SMALL_SAMPLE}): treat kappa as indicative only")
    if shared and (kappa is None or wkappa is None):
        notes.append("kappa is undefined because both raters gave the same single score to every item; use exact agreement")
    out = {"a": a_name, "b": b_name, "items": len(shared),
           "only_a": len(set(a_scores) - set(b_scores)), "only_b": len(set(b_scores) - set(a_scores)),
           "exact_agreement": round(sum(x == y for x, y in pairs) / len(pairs), 4) if pairs else 0.0,
           "per_criterion": [{"criterion": c, "items": sum(k[1] == c for k in shared),
                              "agreed": sum(a_scores[k] == b_scores[k] for k in shared if k[1] == c)}
                             for c in sorted(load_taxonomy()["rubric_criteria"])],
           "notes": notes}
    if kappa is not None:
        out["kappa"] = round(kappa, 4)
    if wkappa is not None:
        out["weighted_kappa"] = round(wkappa, 4)
    return out


def agreement_summary(rule_findings: list[Finding], labelers: list[Labeler]) -> dict:
    """Rule-vs-labeler for each labeler, plus labeler-vs-labeler for each pair."""
    rule = {(f.record_id, f.criterion): f.score for f in rule_findings if f.layer == "quality_rubric"}
    scores = {lab.name: {k: f.score for k, f in lab.items.items()} for lab in labelers}
    pairs = [compare("rule", rule, lab.name, scores[lab.name]) for lab in labelers]
    pairs += [compare(a.name, scores[a.name], b.name, scores[b.name]) for a, b in combinations(labelers, 2)]
    return {"labelers": [{"name": lab.name, "evaluator": lab.evaluator, "labels": len(lab.items)} for lab in labelers],
            "pairs": pairs}


def label_disagreements(rule_findings: list[Finding], labelers: list[Labeler]) -> list[dict]:
    """ADR 0001 D8: records where a human (or LLM) label differs from the rule score."""
    rule = {(f.record_id, f.criterion): f for f in rule_findings if f.layer == "quality_rubric"}
    out = []
    for lab in labelers:
        for key in sorted(set(rule) & set(lab.items)):
            if rule[key].score != lab.items[key].score:
                out.append({"record_id": key[0], "kind": DISAGREE_LABEL, "criterion": key[1],
                            "rule_score": rule[key].score, "rule_evidence": rule[key].evidence,
                            "labeler": lab.name, "label_score": lab.items[key].score,
                            "label_evidence": lab.items[key].evidence})
    return sorted(out, key=lambda d: (d["record_id"], d["criterion"], d["labeler"]))


# ---------------------------------------------------------------- label sheet


def select_label_sample(rule_findings: list[Finding], record_ids: list[str], size: int, seed: int = 7) -> list[str]:
    """Deterministic sample for double labelling, half from records the rubric flagged.

    Stratifying matters: a sample of only clean records cannot show whether people and rules
    disagree about problems. Labelers are never shown which stratum a record came from.
    """
    if size < 1:
        raise ValueError("sample size must be at least 1")
    flagged = {f.record_id for f in rule_findings if f.layer == "quality_rubric" and f.score < 2}
    ids = sorted(record_ids)
    if size >= len(ids):
        return ids
    rng = random.Random(seed)
    first = [r for r in ids if r in flagged]
    rest = [r for r in ids if r not in flagged]
    chosen = rng.sample(first, min(len(first), (size + 1) // 2))
    chosen += rng.sample(rest, min(len(rest), size - len(chosen)))
    if len(chosen) < size:  # not enough clean records: top up from the flagged ones
        left = [r for r in first if r not in chosen]
        chosen += rng.sample(left, size - len(chosen))
    return sorted(chosen)


def build_label_sheet(rows: list[dict]) -> str:
    """JSONL for labelers: source text and model output only, never rule scores or evidence."""
    criteria = load_taxonomy()["rubric_criteria"]
    how = ("Score each criterion 0, 1 or 2 using the anchors in docs/spec/quality-rubric.md. Return one finding per "
           "criterion per record, in the shape of docs/examples/finding.example.json, with layer 'quality_rubric', "
           "evaluator 'human', non-empty evidence and review tags from contracts/taxonomy.json.")
    return "".join(json.dumps({**row, "criteria": [{"criterion": c, "question": q} for c, q in sorted(criteria.items())],
                               "how_to_return": how}, sort_keys=True) + "\n" for row in rows)
