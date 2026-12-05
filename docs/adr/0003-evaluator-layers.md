# ADR 0003: Evaluator layers, finding conventions and skip rules

- Status: Accepted
- Date: 2026-12-02
- Builds on: ADR 0001 (D1, D4-D8), ADR 0002 (D3, D5)

## Context

Milestone 3 implements the four layers promised in ADR 0001: schema,
grounding, field match and quality rubric. The finding contract fixes the
shape (`layer`, `criterion`, `score` 0-2, `evidence`, `tags`) but leaves open
which criteria the non-rubric layers use, how they tag, what happens when a
check cannot run, and where rubric thresholds live. These decisions keep the
layers comparable and the report (Milestone 4) simple.

## Decisions

### D1. Every layer emits contract-valid findings, enforced at construction
Evaluators build findings only through `make_finding`, which validates against
`contracts/finding.schema.json` with the in-repo validator and checks tags
and rubric criteria against `contracts/taxonomy.json`. A violation raises
`FindingError`: it is a bug in an evaluator, never data. Tests re-validate
every finding from the 20 simulated records independently.

### D2. One finding per check, pass or fail, so the report can count
Passing checks emit score 2 with evidence. Without them Milestone 4 could not
compute pass rates or score distributions. Granularity:
- schema: `RESPONSE_PARSEABLE` once per record; `SCHEMA_VALID` once, or once
  per violation (with the offending field).
- grounding: `VALUE_IN_SOURCE` per non-derived field.
- field match: `FIELD_VALUE_MATCH` per gold field. An unparseable or missing
  response fails every field, so per-field accuracy includes parse failures.
- rubric: one finding per criterion per record. The worst check decides the
  score and the evidence lists all shortfalls. Several rules feed one criterion
  (R1 has four), so one score per criterion keeps the 0/1/2 distribution
  meaningful.

### D3. Tags: rubric uses review tags; other layers may also use failure classes
Rubric findings use review tags only, as the rubric spec says. Schema, grounding
and field match also use failure classes directly (`MISSING_FIELD`, `WRONG_TYPE`,
`FORMAT_ERROR`...), because several classes (WRONG_TYPE, MISSING_FIELD) have no
review tag. Everything must exist in the taxonomy; a test checks every tag maps
to an existing class.

Gap: the taxonomy has no generic "wrong value" class. A text or number that
differs from gold is tagged `HALLUCINATED_VALUE`, or `INCONSISTENT_RECORD` when
the record's own arithmetic fails. A class for plain wrong values is a taxonomy
change for a later milestone; this ADR does not change the contract.

### D4. A check that cannot run is skipped and reported, not scored
When inputs are structurally unusable (text in a number field, non-ISO date,
no parsed output) the dependent check emits no finding and records a `Skip`
(written to `skipped_checks.jsonl`, counted in the manifest). This extends
ADR 0001 D4: structure is the schema layer's job, and cross-field rules do not
pile secondary findings on a structurally broken record. Skips are visible, so
they cannot silently improve a pass rate. If some of a criterion's checks are
skipped, its evidence says `Not checked: ...`.

### D5. Field match never reads outside the gold; the other layers never read gold
Only field match sees the gold record. A test shows schema, grounding and
rubric output is identical with and without gold. Rubric rules need no gold:
they judge the output (and, for R4, the source text).

### D6. Normalisation is explicit and never guesses
- Money is compared at cent precision; 0.01 tolerance matches ingestion.
- A date string that is not ISO is credited only if it has exactly one valid
  reading that equals gold. `03/04/2026` has two readings and is not credited
  even if one equals gold, because a consumer of the output could not tell.
- Grounding matches dates and money after lossless canonicalisation (score 2)
  and text after lossy normalisation (score 1).
- Numeric text in a number field is the right value in the wrong type:
  field match scores 1 with `WRONG_TYPE`; the schema layer fails it.

### D7. Rubric thresholds live in `config/rubric_config.json`
Each threshold has a value and a written rationale. The loader rejects missing,
unknown, undocumented or inconsistent entries, and a test checks every
threshold name appears in `docs/spec/quality-rubric.md`. Defaults are
assumptions, not facts about invoices (see the spec). Payment terms above 180
days score 0; the earlier example finding showing score 1 for 400 days was
corrected to match.

### D8. Derived fields are checked by rule, opt-in
Grounding by source span fails fields that are computed rather than printed.
`derived_fields` (CLI `--derived-fields total`) switches a field to a rule
check. Only `total = subtotal + tax_amount` has a rule; asking for any other
field raises. Nothing is derived by default because every field in the current
synthetic documents is printed.

## Rejected alternatives

- Omit passing findings: smaller files, but pass rates become impossible.
- Score a skipped check 0 or 2: hides the difference between "failed" and "not
  evaluated".
- One finding per rubric rule: noisier distributions, and R1 would count a
  single bad record up to four times.
- Fuzzy matching (edit distance) for field match: hides the very errors the
  layer exists to report. Normalisation is limited to listed, lossless rules.
- Putting thresholds in code constants: not reviewable as a diff and not
  documented per value.

## Consequences

Positive: uniform findings for the report and viewer; every fault in the
simulated set is caught by a named layer and the others stay clean; skips and
assumptions are visible.

Negative: grounding matches by value anywhere in the document, not by role
(a hallucinated due date equal to the invoice date still grounds); money is
matched only in two-decimal text; R4 is vacuous on the current synthetic sources;
rubric thresholds are assumptions that will need tuning on real data; a taxonomy
gap (D3) forces an imprecise tag for plain wrong values.
