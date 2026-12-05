# ADR 0004: Failure analysis, results contract and label agreement

- Status: Accepted
- Date: 2026-12-03
- Builds on: ADR 0001 (D1, D5, D7, D8), ADR 0003 (D2, D4)

## Context

Milestone 3 produces findings. Milestone 4 must turn them into something a
reviewer can act on, feed the Milestone 5 viewer, and deliver what ADR 0001
promised: counts per failure class (D7), a disagreement view and a measure of
human-vs-rule agreement (D8), without blending layers (D5).

## Decisions

### D1. Three separable stages: findings, analysis, report
`evaluate` writes findings. `analysis/stats.py` computes statistics as pure
functions over findings. `report` assembles `results.json`, validates it, and
renders Markdown from that same dict. The report is a function of
`results.json`, so the report and the viewer cannot disagree, and the
statistics are testable on hand-built findings without any files.

### D2. `results.json` has its own contract
`contracts/results.schema.json` is the source of truth (ADR 0001 D1); the
assembler validates against it before writing, and an invalid result is a bug.
Constraints from the dependency-free validator shape it: no `$ref` (the finding
shape is copied inline, and a test fails if the copy drifts from
`finding.schema.json`), no maps (lists of objects), no null (optional parts are
omitted). `UNCLASSIFIED` is the one value outside the taxonomy's failure
classes and is a documented enum member.

### D3. Per-layer verdicts over all records; not-evaluated is its own column
A record's verdict in a layer is fail / partial / pass from its lowest finding
score, or not evaluated if the layer produced none. The denominator is every
record. This is the direct consequence of ADR 0003 D4: if skipped records were
dropped from the denominator, a truncated response would improve the
grounding pass rate.

### D4. Failure classes are counted per record and per finding, and ranked by records
A finding counts once per class it maps to. Ranking uses distinct records
because one defect appears in several layers (a wrong total is a grounding,
field-match and rubric finding); finding counts alone would triple-count it.
The report says so beside the table. Findings below 2 with no tag are
`UNCLASSIFIED` rather than dropped, so the table shows when tagging is
incomplete.

### D5. The disagreement view has exactly the two kinds ADR 0001 names
`RUBRIC_FAILS_DETERMINISTIC_PASSES` requires all three deterministic layers to
be `pass`, so partial, failed and unevaluated records are never mistaken for
rubric-only findings. `LABEL_DIFFERS_FROM_RULE` needs imported labels. The
reverse direction (rubric clean, deterministic layers failing, for example the
hallucinated vendor) is deliberately not a view: it is visible in the layer
table and ADR 0001 does not ask for it.

### D6. Labels reuse the finding contract; no labels are fabricated
Imported labels must satisfy `finding.schema.json` plus a rubric-only check
(layer, criterion, evaluator human or llm, review tags, no duplicates), one
labeler per file. No labels ship with the repository, so the committed sample
report says agreement was not measured. The promised double-labelled sample
needs two real people; this milestone delivers everything needed to collect and
measure it (`label-sheet`, import, metrics) and nothing that pretends it has
been done. Tests use labels marked synthetic.

### D7. Agreement is reported as exact agreement first, kappa second, with caveats
Exact agreement is the headline. Cohen's kappa and quadratic-weighted kappa
(scores are ordinal 0/1/2) are added, omitted when mathematically undefined
(both raters give one identical score throughout), and flagged as indicative
below 30 shared items. Most rubric scores are 2, which makes kappa unstable; a
single constant rater against a varying one gives 0, not "undefined". Kappa
values are verified against hand-computed examples in tests.

### D8. The label sheet hides rule output and is stratified
`label-sheet` shows source text and raw model output only: no rule scores, no
rule evidence, no gold, so labelers are not anchored. It samples half from
records the rubric flagged (deterministic, seeded), because a sample of clean
records cannot reveal disagreement. Cost: stratification means the sample is
not representative, so agreement on it should not be read as a population
estimate.

### D9. Worst-examples ordering is a reading order
Ordered by score-0 findings, then failing layers, then score-1 findings. An
earlier draft put failing layers first and ranked an unparseable response
last, because its dependent layers were not evaluated rather than failed.
Nothing is summed across layers, consistent with D5 of ADR 0001.

### D10. A committed sample, guarded by a test
`docs/reports/eval_simulated_v1.md` and `results_simulated_v1.json` are produced
from the committed fixtures. A test regenerates them through the CLI and
demands byte equality. To keep that reproducible, outputs never embed
machine paths (the rubric config is recorded repo-relative, and the run's
sources path is not recorded).

## Rejected alternatives

- A single headline score or "overall pass rate": hides which layer fails (ADR
  0001 D5).
- Dropping not-evaluated records from percentages: flatters layers that skip.
- Ranking failure classes by finding count: triple-counts multi-layer defects.
- Bundling invented human labels so the agreement table is non-empty: it would
  report agreement between rules and rules.
- Rendering the report from findings directly: a second source of numbers that
  can drift from `results.json`.
- Showing the rule's score to labelers: anchors them and inflates agreement.

## Consequences

Positive: every number in the report traces to `results.json`, which is
contract-checked; the viewer needs no analysis logic; skipped checks and
untagged findings are visible; the label workflow is ready for real labelers.

Negative: agreement is unmeasured until two people label a sample; kappa is
unstable on score-2-heavy data; failure-class findings overstate distinct
defects; the results contract duplicates the finding shape and needs the drift
test; the simulated-data counts say nothing about a real model.
