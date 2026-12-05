# ExtractEval

Evaluation workbench for LLM-based structured data extraction (invoice-style
records). Validates data pipelines, scores model output in separate layers,
and explains failures. Design decisions are in `docs/adr/`.

## Quick start

```bash
# Python 3.10+, no required dependencies (XLSX needs: pip install openpyxl)
export PYTHONPATH=src            # or: pip install -e .
python -m extracteval generate-data --out data
python -m extracteval ingest data/malformed/invoices_malformed.csv --out out/ingest_malformed
python -m unittest discover -s tests -v     # or: pytest

# Milestone 2: record simulated responses, then replay them offline
python -m extracteval run --provider simulated --save-fixtures data/fixtures/simulated_v1.jsonl --out out/run_simulated
python -m extracteval run --provider replay --fixtures data/fixtures/simulated_v1.jsonl --out out/run_replay

# Milestone 3: score run output with the four evaluator layers
python -m extracteval evaluate --responses out/run_replay/responses.jsonl --out out/eval
#   writes findings.jsonl, skipped_checks.jsonl, evaluation_manifest.json (per-layer score counts, no blended score)
#   --rubric-config <file> overrides config/rubric_config.json; --derived-fields total checks total by rule

# Milestone 4: failure analysis and report
python -m extracteval report --eval out/eval --responses out/run_replay/responses.jsonl \
    --run-manifest out/run_replay/run_manifest.json --out out/report
#   writes results.json (contracts/results.schema.json) and evaluation_report.md
#   --labels a.jsonl b.jsonl imports human/LLM rubric labels and measures agreement
python -m extracteval label-sheet --eval out/eval --responses out/run_replay/responses.jsonl --size 10 --out out/labels
#   a stratified sample to label by hand; it never shows rule scores
# Regenerate the committed sample (a test fails if it is stale):
#   cp out/report/evaluation_report.md docs/reports/eval_simulated_v1.md
#   cp out/report/results.json docs/reports/results_simulated_v1.json

# Milestone 5: viewer (read-only; validates results.json against the contract before rendering)
cd viewer && npm install && npm run build && npm run serve   # then open http://localhost:8000/viewer/
#   opens docs/reports/results_simulated_v1.json by default; ?results=<url> or the file picker loads another
#   views: All / Failures / Disagreements; filters: layer, tag, criterion, score, evaluator, search
#   inspector: source text (extracted values highlighted), extracted vs gold, findings with evidence, skipped checks
npm run check && npm test        # type check; unit tests incl. contract check of the committed sample

# Optional live run (needs ANTHROPIC_API_KEY and an explicit model id)
python -m extracteval run --provider anthropic --model <model-id> --save-fixtures data/fixtures/live.jsonl
```

## Layout

```
contracts/   JSON Schema contracts and taxonomy (source of truth)
config/      rubric thresholds, each documented (rubric_config.json)
data/        seeded datasets, source documents, recorded fixtures
docs/        ADRs, specs, rubric, examples
src/         extracteval package (ingest, runner, evaluators, analysis, schema, checks, CLI)
viewer/      TypeScript results viewer (no runtime dependencies)
.github/     CI: Python tests (3.10, 3.12), viewer check, build and test
tests/       unit and dataset tests
```

## Milestones

1. Foundations and data contracts (done)
2. Runner and fixtures (done)
3. Evaluators: schema, grounding, field match, quality rubric (done)
4. Failure analysis and reports (done; real double-labelled sample still needs two human labelers)
5. TypeScript viewer, CI, polish (done)
