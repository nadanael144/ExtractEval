# ADR 0001: Architecture and Trade-offs

- Status: Accepted (amended 2026-12-01: D1 revised, D8 added)
- Date: 2026-12-01

## Context

ExtractEval measures how reliably an LLM extracts structured invoice records
from messy inputs, and explains failures. It must run locally, be
deterministic in tests, and be easy to review.

Pipeline: Ingest -> Validate (bad rows to quarantine) -> Run model (live or
replayed) -> Evaluate (schema, grounding, field match, quality rubric) ->
Failure analysis -> Report -> TypeScript viewer.

## Decisions

### D1. JSON Schema contracts are the single source of truth (amended)
Contracts live in `contracts/`. Python validates against them directly with a
small in-repo validator (`schema.py`, standard library only); TypeScript will
validate the same files in Milestone 5.

Amendment: the first draft said "pydantic models derived from the schema".
We replaced that with a dependency-free validator because the core then runs
on a bare Python install, and every violation maps to a stable reason code
instead of a library's error format.

Costs and mitigations:
- A hand-written validator can drift from the JSON Schema standard.
  Mitigation: it supports a fixed keyword list, raises on unknown types and
  formats, and a test fails if any contract uses an unsupported keyword.
- CI in Milestone 5 will cross-check our validator against `jsonschema`.

### D2. Python core, TypeScript viewer
Python runs the pipeline and evaluators. TypeScript only reads results and
renders them. One implementation of the logic, two languages used where each
fits.

### D3. Replayable model runs
Model responses are saved as fixtures. Tests replay them; live calls are
opt-in. Cost: fixtures can go stale and must be refreshed deliberately.

### D4. Quarantine, don't crash
Malformed rows go to `quarantine.jsonl` with reason codes and the raw row.
The run continues. The report always shows the quarantine rate so bad data
is never silently dropped.

Related rule: cross-field business rules run only when the row is
structurally valid, so one bad field does not cause noisy secondary findings.

### D5. Separate layers, no blended score
Schema, grounding, field match and quality rubric are reported separately.
We never combine them into one number, because a single score hides which
kind of failure is happening.

### D6. Grounding by source-span check
A value is grounded if it can be matched in the source text (exact, then
normalized). Ungrounded values are flagged as likely hallucinations.
Limit: valid inferences and computed fields are not literally in the source;
those fields are marked `derived` and checked by rule instead.

### D7. Failure taxonomy over raw error logs
Every finding maps to a named failure class (`contracts/taxonomy.json`), so
counts per class show what to fix first.

### D8. Add a structured quality rubric next to the deterministic checks
Deterministic checks answer: is the output well-formed and supported by the
source? They cannot answer: would a careful reviewer accept this? A record
can pass the schema and be fully grounded, yet have a due date 400 days after
the invoice date, or a tax rate nobody uses.

So we add a rubric layer with four criteria (value plausibility, structural
completeness, domain consistency, ambiguity handling). Rules that keep it
auditable:
- Scores are 0, 1 or 2 with written anchors (`docs/spec/quality-rubric.md`).
- Every score is a finding with `evidence` text and review tags. No evidence,
  no finding (the finding contract rejects it).
- Rubric findings use the same shape as every other layer
  (`contracts/finding.schema.json`), so reports and the viewer treat them
  uniformly.
- Evaluators are tagged `rule`, `human` or `llm`. Rule-based checks come
  first and are fully reproducible. Human or LLM labels can be imported in
  the same shape and compared against rules.
- No weighted total. The report shows per-criterion score distributions and
  tag counts, and a disagreement view lists records that pass deterministic
  layers but fail the rubric.

Costs:
- Plausibility thresholds encode assumptions (for example, normal payment
  terms of 15-60 days). They live in configuration and each one is documented.
- Human rubric labels cost time and vary between reviewers. Milestone 4 will
  measure agreement on a small double-labeled sample.

## Rejected alternatives

- Single LLM-as-judge score: non-deterministic, hard to debug, hides failure
  type. May be added later as one optional rubric evaluator, never the only one.
- Weighted sum of all layers: easy to read, impossible to audit.
- Rubric scores without evidence text: cannot be reviewed or disputed.
- pydantic plus jsonschema as core dependencies: convenient, but adds
  install requirements and separate error formats (see D1).
- Existing eval frameworks only: fast, but hides the design decisions this
  project exists to show.
- Database for results: unnecessary at this scale; JSON files are diffable.
- Backend web app or chat UI: out of scope.

## Consequences

Positive: reproducible, reviewable, clearly modular; contracts keep Python and
TypeScript in sync; quality findings are inspectable alongside schema and
grounding.

Negative: more upfront structure than a script; a custom validator to
maintain; fixture upkeep; heuristic grounding and plausibility rules.
