# Evaluation report and failure analysis (Milestone 4)

Turns the findings from Milestone 3 into counts a reviewer can act on. Every
number in `evaluation_report.md` is derived from `results.json`, which is
validated against `contracts/results.schema.json` before it is written.

## Pipeline

```bash
python -m extracteval run --provider replay --fixtures data/fixtures/simulated_v1.jsonl --out out/run_replay
python -m extracteval evaluate --responses out/run_replay/responses.jsonl --out out/eval
python -m extracteval report --eval out/eval --responses out/run_replay/responses.jsonl \
    --run-manifest out/run_replay/run_manifest.json --out out/report
```

`report` reads the folder written by `evaluate`, the run's `responses.jsonl`
and the source documents. It refuses (exit code 2) if they do not belong
together: findings for records with no response, a response with no findings,
or findings from an evaluator other than `rule` (labels come in through
`--labels`). Output: `results.json` and `evaluation_report.md`.

## Definitions

**Layer verdict (per record, per layer).** `fail` if any finding scored 0,
else `partial` if any scored 1, else `pass`. A layer that produced no finding
for a record is `not_evaluated`. Layers are never combined into one score
(ADR 0001 D5); there is no overall number anywhere in the output.

**Denominator.** Percentages use *all* records. Records a layer could not
evaluate (ADR 0003 D4: no parsed output, no source text) appear in their own
column, so a skipped check can never raise a pass rate.

**Field results.** For the two layers that emit one finding per field
(grounding, field match): count of records scoring 2, 1, 0 or not evaluated, per
field. If a record has several findings for one field, the lowest counts.

**Rubric by criterion.** Distribution of 2 / 1 / 0 / not evaluated for each of
R1-R4, with no weighting between criteria.

**Failure classes (ADR 0001 D7).** Each finding below 2 is mapped to failure
classes through its tags (a failure-class tag is itself; a review tag maps via
`taxonomy.json`). A finding with no tag is `UNCLASSIFIED`. A finding counts once
per class it maps to. Per class the report gives:
- *Records*: distinct records affected. This is the number to rank by.
- *Findings*: how many findings fell in the class.
- *Seen in layers*: where the class was visible.
- *Example*: the lowest-scoring finding (ties: first record id).

One defect usually appears in several layers (a wrong total is flagged by
grounding, field match and the rubric), so findings overstate how many
distinct defects exist. Read *Records* as the size of the problem.

**Top tags.** The same counting for individual tags, most records first.

**Disagreement view (ADR 0001 D8).**
- `RUBRIC_FAILS_DETERMINISTIC_PASSES`: a record that is `pass` on schema,
  grounding *and* field match yet scores below 2 on a rubric criterion; one
  row per criterion. A record with a partial, failed or unevaluated
  deterministic layer is not listed.
- `LABEL_DIFFERS_FROM_RULE`: an imported human or LLM label whose score
  differs from the rule score on the same record and criterion.

On the simulated data the first list is empty: every rubric-flagged record
also fails or partially fails a deterministic layer. That is a finding about
the simulator's faults, not evidence that the rubric adds nothing.

**Worst examples.** Records ordered by number of score-0 findings, then number
of failing layers, then number of score-1 findings, then record id. Score-0
findings come first so that an unusable response (every field fails, later
layers not evaluated) ranks at the top. This is a reading order, not a score.
The report shows each record's findings below 2 with their evidence, capped at
six per record (the rest are in `results.json`).

**Skipped checks.** Per layer, how many checks emitted no finding and for which
records. Reasons are in `results.json`.

## Rubric labels and agreement

ADR 0001 D8 says human or LLM labels use the finding shape and are compared
against the rules. Nothing ships with the repository: until real labels are
imported the report states that agreement was not measured.

**Label file.** JSONL, one finding per line, one file per labeler (the file name
is the labeler's name; `rule` is reserved). Each line must satisfy
`contracts/finding.schema.json` and also have `layer: quality_rubric`, a
criterion from the taxonomy, `evaluator` `human` or `llm` (one type per file),
review tags only, and no duplicate (record, criterion).

```bash
python -m extracteval report --eval out/eval --responses out/run_replay/responses.jsonl \
    --labels labels/ann.jsonl labels/bob.jsonl --out out/report
```

**Sample for labelling.**
`python -m extracteval label-sheet --eval out/eval --responses ... --size 10`
writes `label_sheet.jsonl`: source text and raw model output per record, the
criteria and how to return labels. It never includes rule scores, rule
evidence or the gold record. The sample is deterministic (`--seed`) and
stratified: half the records come from those the rubric flagged, because a
sample of only clean records cannot show where people and rules differ.
Two people label the same sheet independently.

**Metrics** for each pair (rule vs each labeler, then each labeler pair), over
the (record, criterion) items both scored:
- exact agreement (the primary number),
- Cohen's kappa and quadratic-weighted kappa over scores 0/1/2,
- per-criterion agreed/items, and counts of items only one side scored.

Caveats the report prints: fewer than 30 shared items means kappa is only
indicative; kappa is *undefined* when both raters give one identical score to
every item (then rely on exact agreement). A single constant rater against a
varying one gives kappa 0. Because most rubric scores are 2, kappa is unstable
on this data.

## results.json

Contract: `contracts/results.schema.json`. Top-level keys: `schema_version`,
`run` (provider, model, prompt version, `simulated`; omitted without
`--run-manifest`), `rubric_config`, `records_total`, `layer_results`,
`field_results`, `rubric_distribution`, `failure_classes`, `tag_counts`,
`disagreements`, `agreement` (only with labels), `worst_examples` and
`records`. Each record carries source text, extracted output, gold, parse
error, format quirks, per-layer verdicts, all findings and skipped checks, which
is what the Milestone 5 viewer needs. Optional parts are omitted, never null,
and lists are arrays of objects, because the in-repo validator has no map or
null support (ADR 0001 D1). The injected-fault answer key from simulated
fixtures is never an input, and a test checks no fault name appears in the
output.

## Sample output

`docs/reports/eval_simulated_v1.md` and `docs/reports/results_simulated_v1.json`
are produced from the committed simulated fixtures with the commands above. A
test regenerates them and fails if they differ, so they cannot go stale.

## Limits

- Counts come from 20 simulated records with known injected faults; they
  demonstrate that the analysis works, not how any real model performs.
- No real human labels exist yet, so the rubric rules are unvalidated against
  people (ADR 0001 D8 cost).
- Failure-class counts cannot separate one defect seen by three layers from
  three defects; use *Records* and the layer breakdown together.
- Field results cover grounding and field match only; schema and rubric
  findings are per criterion.
