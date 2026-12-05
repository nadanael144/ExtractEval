# Evaluation report

> Responses come from a rule-based simulator with injected faults, not a real LLM.

- Run: `replay` / `replay of simulated/simulated-extractor-v1` (prompt v1)
- Records: **20**
- Rubric thresholds: `config/rubric_config.json` (version 1)

Layers are reported separately and never combined into one score (ADR 0001, D5). Percentages use all 20 records as the denominator; a record a layer could not evaluate is counted under *Not evaluated*, so skipped checks never raise a pass rate.

## Layer results

| Layer | Pass | Partial | Fail | Not evaluated |
|---|---|---|---|---|
| Schema | 14 (70.0%) | 2 (10.0%) | 4 (20.0%) | 0 (0.0%) |
| Grounding | 16 (80.0%) | 0 (0.0%) | 3 (15.0%) | 1 (5.0%) |
| Field match | 13 (65.0%) | 1 (5.0%) | 6 (30.0%) | 0 (0.0%) |
| Quality rubric | 15 (75.0%) | 0 (0.0%) | 4 (20.0%) | 1 (5.0%) |

Per record: **Fail** = any finding scored 0; **Partial** = lowest score is 1; **Pass** = every finding scored 2.

## Field results

| Field | Field match: exact / partial / wrong / not evaluated | Grounding: grounded / partial / ungrounded / not evaluated |
|---|---|---|
| invoice_id | 19 / 0 / 1 / 0 | 19 / 0 / 0 / 1 |
| vendor_name | 18 / 0 / 2 / 0 | 18 / 0 / 1 / 1 |
| invoice_date | 18 / 0 / 2 / 0 | 19 / 0 / 0 / 1 |
| due_date | 17 / 1 / 2 / 0 | 18 / 0 / 1 / 1 |
| currency | 19 / 0 / 1 / 0 | 19 / 0 / 0 / 1 |
| subtotal | 19 / 0 / 1 / 0 | 19 / 0 / 0 / 1 |
| tax_amount | 18 / 0 / 2 / 0 | 18 / 0 / 0 / 2 |
| total | 17 / 1 / 2 / 0 | 18 / 0 / 1 / 1 |

## Quality rubric by criterion

| Criterion | 2 | 1 | 0 | Not evaluated |
|---|---|---|---|---|
| R1_VALUE_PLAUSIBILITY | 18 (90.0%) | 0 (0.0%) | 1 (5.0%) | 1 (5.0%) |
| R2_STRUCTURAL_COMPLETENESS | 18 (90.0%) | 0 (0.0%) | 1 (5.0%) | 1 (5.0%) |
| R3_DOMAIN_CONSISTENCY | 18 (90.0%) | 0 (0.0%) | 1 (5.0%) | 1 (5.0%) |
| R4_AMBIGUITY_HANDLING | 18 (90.0%) | 0 (0.0%) | 1 (5.0%) | 1 (5.0%) |

## Failure classes (what to fix first)

| Failure class | Records | Findings | Seen in layers | Example |
|---|---|---|---|---|
| FORMAT_ERROR | 4 | 16 | Schema (5), Field match (10), Quality rubric (1) | INV-100008: response is not usable JSON: invalid JSON: Expecting property name enclosed in double quotes |
| HALLUCINATED_VALUE | 3 | 5 | Grounding (3), Field match (2) | INV-100004: date '2027-11-21' does not appear in the source text under any reading. |
| AMBIGUITY_MISHANDLED | 1 | 2 | Field match (1), Quality rubric (1) | INV-100018: '12/09/2026' is ambiguous (2026-09-12 or 2026-12-09); not credited even though one reading equals gold '2026-09-12'. |
| INCONSISTENT_RECORD | 1 | 2 | Field match (1), Quality rubric (1) | INV-100016: 969.34 differs from gold 881.84 by 87.50. |
| MISSING_FIELD | 1 | 2 | Schema (1), Field match (1) | INV-100020: MISSING_FIELD: required field is missing. |
| WRONG_TYPE | 1 | 2 | Schema (1), Field match (1) | INV-100010: WRONG_TYPE: expected number, got str. |
| IMPLAUSIBLE_VALUE | 1 | 1 | Quality rubric (1) | INV-100004: due_date is 400 days after invoice_date; typical terms are 15-60 days and more than 180 is treated as absurd. |
| PARTIAL_EXTRACTION | 1 | 1 | Quality rubric (1) | INV-100020: required field tax_amount is missing. |

Ranked by records affected. One defect can appear in several layers (a wrong total is flagged by grounding, field match and the rubric), so read *Records* as the size of the problem and the layer breakdown as where it is visible. `UNCLASSIFIED` means a finding below 2 that carries no tag.

## Top tags

| Tag | Failure class | Records | Findings |
|---|---|---|---|
| NON_STANDARD_FORMAT | FORMAT_ERROR | 3 | 3 |
| UNSUPPORTED_INFERENCE | HALLUCINATED_VALUE | 3 | 3 |
| FORMAT_ERROR | FORMAT_ERROR | 2 | 13 |
| HALLUCINATED_VALUE | HALLUCINATED_VALUE | 2 | 2 |
| AMBIGUITY_UNRESOLVED | AMBIGUITY_MISHANDLED | 1 | 2 |
| MISSING_FIELD | MISSING_FIELD | 1 | 2 |
| WRONG_TYPE | WRONG_TYPE | 1 | 2 |
| INCOMPLETE_STRUCTURE | PARTIAL_EXTRACTION | 1 | 1 |
| INCONSISTENT_RECORD | INCONSISTENT_RECORD | 1 | 1 |
| INCONSISTENT_TOTALS | INCONSISTENT_RECORD | 1 | 1 |
| UNREALISTIC_DATE_RANGE | IMPLAUSIBLE_VALUE | 1 | 1 |

## Disagreement view

### Passes every deterministic layer, scores below 2 on the rubric

None: no record passed all three deterministic layers and still scored below 2 on the rubric.

### Human or LLM label differs from the rule score

No labels imported (`--labels`), so this comparison was not run.

## Rubric agreement

Not measured: no human or LLM labels were imported. ADR 0001 (D8) plans a small double-labelled sample; until one is imported, the rubric rules are unvalidated against people.

## Worst examples (with evidence)

### INV-100008

Failing layers: Schema, Field match.

- Schema / RESPONSE_PARSEABLE (score 0): response is not usable JSON: invalid JSON: Expecting property name enclosed in double quotes
- Field match / FIELD_VALUE_MATCH / currency (score 0): no usable output, so gold value 'GBP' was not extracted (invalid JSON: Expecting property name enclosed in double quotes).
- Field match / FIELD_VALUE_MATCH / due_date (score 0): no usable output, so gold value '2026-11-11' was not extracted (invalid JSON: Expecting property name enclosed in double quotes).
- Field match / FIELD_VALUE_MATCH / invoice_date (score 0): no usable output, so gold value '2026-09-12' was not extracted (invalid JSON: Expecting property name enclosed in double quotes).
- Field match / FIELD_VALUE_MATCH / invoice_id (score 0): no usable output, so gold value 'INV-100008' was not extracted (invalid JSON: Expecting property name enclosed in double quotes).
- Field match / FIELD_VALUE_MATCH / subtotal (score 0): no usable output, so gold value 3897.28 was not extracted (invalid JSON: Expecting property name enclosed in double quotes).
- ... and 3 more findings below 2 for this record (see results.json).

### INV-100018

Failing layers: Schema, Field match, Quality rubric.

- Schema / SCHEMA_VALID / due_date (score 0): INVALID_FORMAT: '27/09/2026' is not a valid YYYY-MM-DD date.
- Schema / SCHEMA_VALID / invoice_date (score 0): INVALID_FORMAT: '12/09/2026' is not a valid YYYY-MM-DD date.
- Field match / FIELD_VALUE_MATCH / due_date (score 1): '27/09/2026' reads as gold '2026-09-27' but is not in YYYY-MM-DD form.
- Field match / FIELD_VALUE_MATCH / invoice_date (score 0): '12/09/2026' is ambiguous (2026-09-12 or 2026-12-09); not credited even though one reading equals gold '2026-09-12'.
- Quality rubric / R4_AMBIGUITY_HANDLING / invoice_date (score 0): invoice_date '12/09/2026' could be 2026-09-12 or 2026-12-09; the output kept the ambiguous date instead of resolving it. due_date '27/09/2026' is unambiguous (reads as 2026-09-27) but was not normalised to YYYY-MM-DD.

### INV-100004

Failing layers: Grounding, Field match, Quality rubric.

- Grounding / VALUE_IN_SOURCE / due_date (score 0): date '2027-11-21' does not appear in the source text under any reading.
- Field match / FIELD_VALUE_MATCH / due_date (score 0): '2027-11-21' differs from gold '2026-11-01'.
- Quality rubric / R1_VALUE_PLAUSIBILITY / due_date (score 0): due_date is 400 days after invoice_date; typical terms are 15-60 days and more than 180 is treated as absurd.

### INV-100016

Failing layers: Grounding, Field match, Quality rubric.

- Grounding / VALUE_IN_SOURCE / total (score 0): amount 969.34 does not appear in the source text.
- Field match / FIELD_VALUE_MATCH / total (score 0): 969.34 differs from gold 881.84 by 87.50.
- Quality rubric / R3_DOMAIN_CONSISTENCY / total (score 0): total 969.34 differs from subtotal 881.84 + tax_amount 0.00 = 881.84.

### INV-100020

Failing layers: Schema, Field match, Quality rubric.

- Schema / SCHEMA_VALID / tax_amount (score 0): MISSING_FIELD: required field is missing.
- Field match / FIELD_VALUE_MATCH / tax_amount (score 0): field is missing; gold is 46.11.
- Quality rubric / R2_STRUCTURAL_COMPLETENESS / tax_amount (score 0): required field tax_amount is missing.

## Skipped checks

| Layer | Skipped checks | Records |
|---|---|---|
| Schema | 1 | INV-100008 |
| Grounding | 2 | INV-100008, INV-100020 |
| Quality rubric | 1 | INV-100008 |

A skipped check emits no finding because its input was unusable (ADR 0003, D4); the reason for each is in results.json.
