"""Assemble results.json from evaluation output, failure analysis and optional labels.

The output is validated against contracts/results.schema.json before it is written; an
invalid result is a bug here, never data. The answer key from simulated runs (fixture meta)
is never an input, so nothing in results can leak it.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..contracts import load_schema
from ..evaluators.common import LAYERS, EvalInput, Finding, Skip, finding_from_dict
from ..evaluators.pipeline import load_inputs
from ..schema import validate_instance
from . import stats
from .labels import (
    LabelError, Labeler, agreement_summary, check_labels_cover_known_records, label_disagreements,
)

SCHEMA_VERSION = 1


class ResultsError(ValueError):
    """Inputs to the report do not fit together, or the assembled results violate their contract."""


def _read_jsonl(path) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except FileNotFoundError as exc:
        raise ResultsError(f"file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ResultsError(f"{path}: invalid JSON line: {exc.msg}") from exc


def load_eval_dir(eval_dir) -> tuple[list[Finding], list[tuple[str, Skip]], dict]:
    """Read findings.jsonl, skipped_checks.jsonl and evaluation_manifest.json written by `evaluate`."""
    eval_dir = Path(eval_dir)
    findings = [finding_from_dict(d) for d in _read_jsonl(eval_dir / "findings.jsonl")]
    non_rule = sorted({f.evaluator for f in findings} - {"rule"})
    if non_rule:
        raise ResultsError(f"{eval_dir}/findings.jsonl holds {non_rule} findings; import labels with --labels instead")
    skips = [(d["record_id"], Skip(d["layer"], d["scope"], d["reason"])) for d in _read_jsonl(eval_dir / "skipped_checks.jsonl")]
    manifest_path = eval_dir / "evaluation_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    return findings, skips, manifest


def run_info_from_manifest(path) -> dict:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ResultsError(f"run manifest not found: {path}") from exc
    model = raw.get("model", "")
    info = {"provider": raw["provider"], "model": model,
            "simulated": raw["provider"] == "simulated" or "simulated" in model}
    if "prompt_version" in raw:
        info["prompt_version"] = str(raw["prompt_version"])
    return info  # the sources path is left out on purpose: it is whatever the user typed, so not reproducible


def _record_entry(inp: EvalInput, findings: list[Finding], skips: list[Skip], verdicts: dict[str, str]) -> dict:
    entry = {"record_id": inp.record_id, "format_quirks": list(inp.format_quirks),
             "layer_verdicts": [{"layer": l, "verdict": verdicts[l]} for l in LAYERS],
             "findings": [f.to_dict() for f in sorted(findings, key=lambda f: (LAYERS.index(f.layer), f.criterion, f.field or ""))],
             "skipped": [s.to_dict() for s in skips]}
    for key, value in (("source_text", inp.source_text), ("extracted", inp.parsed), ("gold", inp.gold),
                       ("response_error", inp.response_error), ("parse_error", inp.parse_error)):
        if value is not None:
            entry[key] = value
    return entry


def build_results(inputs: list[EvalInput], findings: list[Finding], skips: list[tuple[str, Skip]],
                  manifest: dict | None = None, labelers: list[Labeler] | None = None,
                  run_info: dict | None = None, top: int = 5) -> dict:
    labelers = labelers or []
    record_ids = [i.record_id for i in inputs]
    if len(set(record_ids)) != len(record_ids):
        raise ResultsError("duplicate record ids in responses")
    known = set(record_ids)
    stray = sorted({f.record_id for f in findings} - known)
    if stray:
        raise ResultsError(f"findings for records that have no response (eval dir and responses do not match): {stray}")
    grouped = stats.group_by_record(findings)
    empty = [r for r in record_ids if not grouped.get(r)]
    if empty:
        raise ResultsError(f"records with no findings (eval dir and responses do not match): {empty}")
    for lab in labelers:
        try:
            check_labels_cover_known_records(lab, record_ids)
        except LabelError as exc:
            raise ResultsError(str(exc)) from exc
    if len({lab.name for lab in labelers} | {"rule"}) != len(labelers) + 1:
        raise ResultsError("labeler names must be unique and not 'rule' (they come from the file names)")

    verdicts = stats.layer_verdicts(findings, record_ids)
    skips_by_record: dict[str, list[Skip]] = {}
    for rid, skip in skips:
        skips_by_record.setdefault(rid, []).append(skip)

    results = {
        "schema_version": SCHEMA_VERSION,
        "records_total": len(inputs),
        "layer_results": stats.layer_results(verdicts),
        "field_results": stats.field_results(findings, record_ids),
        "rubric_distribution": stats.rubric_distribution(findings, record_ids),
        "failure_classes": stats.failure_class_counts(findings),
        "tag_counts": stats.tag_counts(findings),
        "disagreements": stats.rubric_vs_deterministic(findings, verdicts) + label_disagreements(findings, labelers),
        "worst_examples": stats.worst_examples(findings, verdicts, top),
        "records": [_record_entry(i, grouped[i.record_id], skips_by_record.get(i.record_id, []), verdicts[i.record_id])
                    for i in inputs],
    }
    if run_info:
        results["run"] = run_info
    cfg = (manifest or {}).get("rubric_config")
    if cfg:
        results["rubric_config"] = {"file": cfg["source"], "version": cfg["version"]}
    if labelers:
        results["agreement"] = agreement_summary(findings, labelers)

    problems = validate_instance(results, load_schema("results"))
    if problems:
        raise ResultsError(f"assembled results violate contracts/results.schema.json: {[f'{p.field}: {p.message}' for p in problems[:5]]}")
    return results


def build_results_from_files(eval_dir, responses_path, sources_path, run_manifest=None, label_paths=(), top: int = 5) -> dict:
    from .labels import load_labels
    findings, skips, manifest = load_eval_dir(eval_dir)
    inputs = load_inputs(responses_path, sources_path)
    labelers = [load_labels(p) for p in label_paths]
    run_info = run_info_from_manifest(run_manifest) if run_manifest else None
    return build_results(inputs, findings, skips, manifest, labelers, run_info, top)


def write_results(out_dir, results: dict, report_markdown: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "evaluation_report.md").write_text(report_markdown, encoding="utf-8")
