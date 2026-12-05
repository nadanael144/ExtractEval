"""Command line interface: generate sample data, ingest files."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .datagen import generate_all
from .analysis import (
    LabelError, ResultsError, build_label_sheet, build_results_from_files, load_eval_dir, render_report,
    select_label_sample, write_results,
)
from .evaluators import RubricConfigError, evaluate_all, load_inputs, load_rubric_config, write_evaluation
from .ingest.pipeline import ingest_paths
from .ingest.report import write_outputs
from .runner import AnthropicProvider, ProviderError, ReplayProvider, SimulatedProvider
from .runner.run import load_sources, run_extraction, save_fixtures, summarize_run, write_run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="extracteval")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate-data", help="write deterministic sample datasets")
    gen.add_argument("--out", default="data")
    gen.add_argument("--seed", type=int, default=7)

    ing = sub.add_parser("ingest", help="validate files and quarantine bad rows")
    ing.add_argument("paths", nargs="+")
    ing.add_argument("--out", default="out/ingest")

    run = sub.add_parser("run", help="run a provider over source documents")
    run.add_argument("--provider", choices=["replay", "simulated", "anthropic"], required=True)
    run.add_argument("--sources", default="data/gold/invoices_source.jsonl")
    run.add_argument("--out", default="out/run")
    run.add_argument("--fixtures", help="fixtures file to replay (provider=replay)")
    run.add_argument("--save-fixtures", help="record responses to this fixtures file")
    run.add_argument("--model", help="model id (required for provider=anthropic)")
    run.add_argument("--seed", type=int, default=7, help="simulated provider seed")

    ev = sub.add_parser("evaluate", help="score run output with the four evaluator layers")
    ev.add_argument("--responses", default="out/run/responses.jsonl")
    ev.add_argument("--sources", default="data/gold/invoices_source.jsonl")
    ev.add_argument("--out", default="out/eval")
    ev.add_argument("--rubric-config", help="rubric thresholds file (default: config/rubric_config.json)")
    ev.add_argument("--derived-fields", nargs="*", default=[], help="fields checked by rule instead of grounding (supported: total)")

    rep = sub.add_parser("report", help="failure analysis: results.json and evaluation_report.md from `evaluate` output")
    rep.add_argument("--eval", default="out/eval", help="folder written by `evaluate`")
    rep.add_argument("--responses", default="out/run/responses.jsonl")
    rep.add_argument("--sources", default="data/gold/invoices_source.jsonl")
    rep.add_argument("--run-manifest", help="run_manifest.json from `run` (records provider and the simulated banner)")
    rep.add_argument("--labels", nargs="*", default=[], help="human/LLM rubric label files (finding shape); one file per labeler")
    rep.add_argument("--top", type=int, default=5, help="number of worst examples")
    rep.add_argument("--out", default="out/report")

    sheet = sub.add_parser("label-sheet", help="write a sample of records for double labelling (no rule scores shown)")
    sheet.add_argument("--eval", default="out/eval")
    sheet.add_argument("--responses", default="out/run/responses.jsonl")
    sheet.add_argument("--sources", default="data/gold/invoices_source.jsonl")
    sheet.add_argument("--size", type=int, default=10)
    sheet.add_argument("--seed", type=int, default=7)
    sheet.add_argument("--out", default="out/labels")

    args = parser.parse_args(argv)

    if args.command == "report":
        return _report(args)
    if args.command == "label-sheet":
        return _label_sheet(args)
    if args.command == "run":
        return _run(args)
    if args.command == "evaluate":
        return _evaluate(args)

    if args.command == "generate-data":
        for name, path in generate_all(args.out, args.seed).items():
            print(f"wrote {name}: {path}")
        return 0

    try:
        result = ingest_paths(args.paths)
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    summary = write_outputs(result, args.out)
    print(f"rows read:   {summary['total_rows']}")
    print(f"accepted:    {summary['accepted']}")
    print(f"quarantined: {summary['quarantined']} ({summary['quarantine_rate']:.1%})")
    for code, count in summary["reason_code_counts"].items():
        print(f"  {code}: {count}")
    print(f"artifacts in {args.out}/")
    return 0


def _make_provider(args):
    if args.provider == "replay":
        if not args.fixtures:
            raise ValueError("--fixtures is required for provider=replay")
        return ReplayProvider(args.fixtures)
    if args.provider == "simulated":
        return SimulatedProvider(args.seed)
    if not args.model:
        raise ValueError("--model is required for provider=anthropic")
    return AnthropicProvider(args.model)


def _run(args) -> int:
    try:
        provider = _make_provider(args)
        items = load_sources(args.sources)
    except (FileNotFoundError, ValueError, ProviderError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    results = run_extraction(provider, items)
    summary = summarize_run(results, provider, args.sources)
    write_run(args.out, results, summary)
    if args.save_fixtures:
        print(f"saved {save_fixtures(args.save_fixtures, results, provider)} fixtures to {args.save_fixtures}")
    print(f"documents:       {summary['total']}")
    print(f"parsed to JSON:  {summary['parsed_ok']}")
    print(f"parse failures:  {summary['parse_failures']}")
    print(f"provider errors: {summary['provider_errors']}")
    print(f"artifacts in {args.out}/")
    return 0


def _evaluate(args) -> int:
    try:
        cfg = load_rubric_config(args.rubric_config)
        inputs = load_inputs(args.responses, args.sources)
        evaluations = evaluate_all(inputs, cfg, frozenset(args.derived_fields))
    except (FileNotFoundError, ValueError, RubricConfigError) as exc:  # RubricConfigError is a ValueError
        print(f"error: {exc}", file=sys.stderr)
        return 2
    summary = write_evaluation(args.out, evaluations, cfg)
    print(f"records:  {summary['records']}")
    print(f"findings: {summary['findings']}")
    for layer, counts in summary["score_counts_by_layer"].items():
        print(f"  {layer:15s} score 0: {counts['0']:3d}   score 1: {counts['1']:3d}   score 2: {counts['2']:3d}")
    print(f"artifacts in {args.out}/")
    return 0


def _report(args) -> int:
    try:
        results = build_results_from_files(args.eval, args.responses, args.sources, args.run_manifest,
                                           args.labels, args.top)
    except (FileNotFoundError, ValueError) as exc:  # ResultsError, LabelError, FindingError are ValueErrors
        print(f"error: {exc}", file=sys.stderr)
        return 2
    write_results(args.out, results, render_report(results))
    print(f"records:         {results['records_total']}")
    for row in results["layer_results"]:
        print(f"  {row['layer']:15s} pass: {row['pass']:3d}   partial: {row['partial']:3d}   fail: {row['fail']:3d}   not evaluated: {row['not_evaluated']:3d}")
    print(f"failure classes: {len(results['failure_classes'])}")
    print("rubric agreement: " + ("measured" if "agreement" in results else "not measured (no labels imported)"))
    print(f"artifacts in {args.out}/")
    return 0


def _label_sheet(args) -> int:
    from .evaluators.pipeline import load_inputs
    try:
        findings, _, _ = load_eval_dir(args.eval)
        inputs = load_inputs(args.responses, args.sources)
        chosen = select_label_sample(findings, [i.record_id for i in inputs], args.size, args.seed)
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    import json
    raw = {json.loads(l)["record_id"]: json.loads(l) for l in open(args.responses, encoding="utf-8") if l.strip()}
    by_id = {i.record_id: i for i in inputs}
    rows = [{"record_id": rid, "source_text": by_id[rid].source_text,
             "model_output": raw[rid].get("response") or f"(no response: {raw[rid].get('error')})"} for rid in chosen]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "label_sheet.jsonl").write_text(build_label_sheet(rows), encoding="utf-8")
    print(f"wrote {len(rows)} records to {out}/label_sheet.jsonl")
    return 0
