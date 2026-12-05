"""Run all four layers over records and write inspectable outputs.

Layers stay separate (ADR 0001 D5): findings are listed per layer and the manifest counts
scores per layer. Nothing here blends layers into a single number.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field as dc_field
from decimal import Decimal
from pathlib import Path

from .common import LAYERS, EvalInput, Finding, Skip
from .field_match import evaluate_field_match
from .grounding import evaluate_grounding
from .rubric import evaluate_rubric
from .rubric_config import RubricConfig, load_rubric_config
from .schema_eval import evaluate_schema


@dataclass
class RecordEvaluation:
    record_id: str
    findings: list[Finding] = dc_field(default_factory=list)
    skipped: list[Skip] = dc_field(default_factory=list)


def evaluate_record(inp: EvalInput, config: RubricConfig | None = None,
                    derived_fields: frozenset[str] = frozenset()) -> RecordEvaluation:
    cfg = config or load_rubric_config()
    result = RecordEvaluation(inp.record_id)
    for output in (
        evaluate_schema(inp),
        evaluate_grounding(inp, derived_fields, cfg.total_tolerance),
        evaluate_field_match(inp),
        evaluate_rubric(inp, cfg),
    ):
        result.findings += output.findings
        result.skipped += output.skipped
    return result


def _read_jsonl(path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_inputs(responses_path, sources_path) -> list[EvalInput]:
    """Join run output (responses.jsonl) with source documents and gold by record_id."""
    sources = {row["record_id"]: row for row in _read_jsonl(sources_path)}
    inputs = []
    for row in _read_jsonl(responses_path):
        if row["record_id"] not in sources:
            raise ValueError(f"record {row['record_id']} has a response but no source row in {sources_path}")
        inputs.append(EvalInput.from_run_row(row, sources[row["record_id"]]))
    return inputs


def evaluate_all(inputs: list[EvalInput], config: RubricConfig | None = None,
                 derived_fields: frozenset[str] = frozenset()) -> list[RecordEvaluation]:
    cfg = config or load_rubric_config()
    return [evaluate_record(inp, cfg, derived_fields) for inp in inputs]


def summarize_evaluation(evaluations: list[RecordEvaluation], cfg: RubricConfig) -> dict:
    """Per-layer score counts and skip counts. Deliberately no combined score."""
    layers = {layer: Counter() for layer in LAYERS}
    skips = {layer: 0 for layer in LAYERS}
    tags = Counter()
    for ev in evaluations:
        for f in ev.findings:
            layers[f.layer][str(f.score)] += 1
            if f.score < 2:
                tags.update(f.tags)
        for s in ev.skipped:
            skips[s.layer] += 1
    return {
        "records": len(evaluations),
        "findings": sum(len(e.findings) for e in evaluations),
        "score_counts_by_layer": {l: {s: layers[l].get(s, 0) for s in ("0", "1", "2")} for l in LAYERS},
        "skipped_checks_by_layer": skips,
        "tag_counts_below_2": dict(sorted(tags.items())),
        "rubric_config": {"source": cfg.source, "version": cfg.version},
    }


def write_evaluation(out_dir, evaluations: list[RecordEvaluation], cfg: RubricConfig) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "findings.jsonl").write_text(
        "".join(json.dumps(f.to_dict(), sort_keys=True) + "\n" for ev in evaluations for f in ev.findings),
        encoding="utf-8")
    (out / "skipped_checks.jsonl").write_text(
        "".join(json.dumps({"record_id": ev.record_id, **s.to_dict()}, sort_keys=True) + "\n"
                for ev in evaluations for s in ev.skipped), encoding="utf-8")
    summary = summarize_evaluation(evaluations, cfg)
    (out / "evaluation_manifest.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary
