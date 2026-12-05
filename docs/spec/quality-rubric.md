# Technical Realism & Quality Rubric

This layer judges whether extracted output is realistic, complete and
internally sound, beyond matching a schema or a string. The rule-based
evaluator is implemented in Milestone 3 (`src/extracteval/evaluators/rubric.py`);
thresholds live in `config/rubric_config.json`.

## Where it fits

Schema -> Grounding -> Field match -> **Quality rubric**. Each layer emits
findings in the same shape (`contracts/finding.schema.json`). Layers are
never blended into one score.

## Scoring

0 = fails, 1 = minor problem, 2 = passes. Every finding needs `evidence`
and zero or more review tags.

| Criterion | 2 | 1 | 0 |
|---|---|---|---|
| R1_VALUE_PLAUSIBILITY | values realistic | one value unusual but possible | value impossible or absurd |
| R2_STRUCTURAL_COMPLETENESS | all fields present and filled | optional part missing | required part missing or empty |
| R3_DOMAIN_CONSISTENCY | fields agree and follow domain rules | small inconsistency | totals or dates contradict each other |
| R4_AMBIGUITY_HANDLING | ambiguity flagged or resolved correctly | resolved with weak support | guessed wrongly or ignored it |

## Rule-based checks (Milestone 3)

One finding per criterion per record. The worst check decides the score; the
evidence lists every check that fell short (or, when all passed, what was
checked). Rules read the parsed output and, for R4, the source text. They never
read the gold record. Thresholds are named below and defined, with a rationale
each, in `config/rubric_config.json`.

| Criterion | Check | 2 | 1 | 0 | Tags (below 2) |
|---|---|---|---|---|---|
| R1 | payment terms = due_date - invoice_date | `payment_terms_typical_min_days` to `payment_terms_typical_max_days` (15-60) | 0 to 14, or 61 to `payment_terms_possible_max_days` (180) | more than 180 | UNREALISTIC_DATE_RANGE |
| R1 | tax rate = tax_amount / subtotal | amount matches a rate in `tax_rates_typical` within `tax_rate_amount_tolerance` | other rate up to `tax_rate_possible_max` | above that, or tax on a zero subtotal | IMPLAUSIBLE_VALUE |
| R1 | subtotal magnitude | above 0 and up to `subtotal_typical_max` | exactly 0, or above the maximum | - | IMPLAUSIBLE_VALUE |
| R1 | calendar year of both dates | `invoice_year_min` to `invoice_year_max` | - | outside the window | IMPLAUSIBLE_VALUE |
| R2 | every required field of `record.schema.json` present and non-blank | all present | reserved (the v1 record has no optional fields) | any missing, null or blank | INCOMPLETE_STRUCTURE |
| R3 | total vs subtotal + tax_amount | within `total_tolerance` (0.01) | up to `total_minor_tolerance` (0.10) | larger | INCONSISTENT_TOTALS |
| R3 | due_date not before invoice_date | on or after | - | before | DOMAIN_RULE_VIOLATION |
| R4 | output date kept in a non-ISO form | ISO | non-ISO but only one reading (`25/12/2026`) | two readings (`03/04/2026`) | NON_STANDARD_FORMAT, AMBIGUITY_UNRESOLVED |
| R4 | ambiguous date in the source text (both day and month at most 12 and different) | not present | an output date equals one reading (chosen without a flag) | no output date equals either reading | AMBIGUITY_UNRESOLVED, EDGE_CASE_MISMATCH |

Notes:

- Negative payment terms are scored once, by R3, not again by R1.
- A check whose inputs are structurally unusable (text in a number field, a
  non-ISO date) is skipped and reported in `skipped_checks.jsonl`; the schema
  layer owns structure. If a criterion has no runnable check it emits no
  finding. When some checks are skipped, the evidence says `Not checked: ...`.
- No parsed output (unparseable or truncated JSON) means no rubric findings.
- R4 is vacuous (score 2, evidence "no ambiguous dates") on current data: the
  synthetic sources never contain an ambiguous date. The rules are covered by
  unit tests with hand-built cases instead.
- The thresholds are assumptions. The least certain is `tax_rates_typical`
  (EUR rates differ by country).

### Thresholds

| Name | Default | Used by |
|---|---|---|
| `payment_terms_typical_min_days` | 15 | R1 terms |
| `payment_terms_typical_max_days` | 60 | R1 terms |
| `payment_terms_possible_max_days` | 180 | R1 terms |
| `tax_rates_typical` | 0, 0.05, 0.14, 0.20 | R1 tax rate |
| `tax_rate_possible_max` | 0.30 | R1 tax rate |
| `tax_rate_amount_tolerance` | 0.01 | R1 tax rate |
| `subtotal_typical_max` | 1,000,000 | R1 subtotal |
| `invoice_year_min` / `invoice_year_max` | 2000 / 2100 | R1 year window |
| `total_tolerance` | 0.01 | R3 totals |
| `total_minor_tolerance` | 0.10 | R3 totals |

The loader rejects a config with a missing, unknown, undocumented or
inconsistent threshold, and a test checks that every threshold is named here.

## The other three layers (Milestone 3)

Each emits findings in the same shape. Criterion names are fixed per layer.
Rubric findings may carry review tags only; other layers may also carry
failure-class tags directly (see ADR 0003).

| Layer | Criterion | Findings | 2 | 1 | 0 |
|---|---|---|---|---|---|
| schema | `RESPONSE_PARSEABLE` | one per record | bare JSON | recovered from a fence or prose (NON_STANDARD_FORMAT) | provider error or unparseable |
| schema | `SCHEMA_VALID` | one pass, or one per violation | satisfies `record.schema.json` | - | violation, tagged by failure class |
| grounding | `VALUE_IN_SOURCE` | one per non-derived field | found verbatim or after date/number normalisation | found only after lossy text normalisation | not found (UNSUPPORTED_INFERENCE) |
| field_match | `FIELD_VALUE_MATCH` | one per gold field | equal (money at cent precision) | right value, wrong form or type; within 0.01 | different, missing, or no usable output |

Grounding checks `derived` fields by rule instead of by source span;
`--derived-fields total` checks total = subtotal + tax_amount. Day/month
ambiguous dates are never credited by field match, even if one reading equals
gold.

## Review tags and failure classes

| Tag | Failure class |
|---|---|
| IMPLAUSIBLE_VALUE | IMPLAUSIBLE_VALUE |
| UNREALISTIC_DATE_RANGE | IMPLAUSIBLE_VALUE |
| INCOMPLETE_STRUCTURE | PARTIAL_EXTRACTION |
| INCONSISTENT_TOTALS | INCONSISTENT_RECORD |
| DOMAIN_RULE_VIOLATION | INCONSISTENT_RECORD |
| AMBIGUITY_UNRESOLVED | AMBIGUITY_MISHANDLED |
| EDGE_CASE_MISMATCH | AMBIGUITY_MISHANDLED |
| UNSUPPORTED_INFERENCE | HALLUCINATED_VALUE |
| NON_STANDARD_FORMAT | FORMAT_ERROR |

A test checks every tag maps to a class that exists.

## Example finding

See `docs/examples/finding.example.json`. One entry (evidence text matches
what the evaluator writes):

```json
{"record_id": "INV-100017", "layer": "quality_rubric", "criterion": "R3_DOMAIN_CONSISTENCY",
 "score": 0, "evaluator": "rule", "field": "total",
 "evidence": "total 1450.00 differs from subtotal 1200.00 + tax_amount 168.00 = 1368.00.",
 "tags": ["INCONSISTENT_TOTALS"]}
```

## Evaluation report (Milestone 4)

Implemented; see `docs/spec/evaluation-report.md` for every definition and
`docs/reports/eval_simulated_v1.md` for a generated example. Layout:

```
## Layer results            Pass / Partial / Fail / Not evaluated, one row per layer
## Field results            per field: field match and grounding
## Quality rubric by criterion   2 / 1 / 0 / Not evaluated per criterion
## Failure classes (what to fix first)
## Top tags
## Disagreement view        rubric below 2 while deterministic layers pass; labels that differ from rules
## Rubric agreement         exact agreement and kappa, once labels are imported
## Worst examples (with evidence)
## Skipped checks
```

## TypeScript viewer (Milestone 5)

- Reads `results.json`, typed from the contracts.
- Layer chips: Schema, Grounding, Field match, Quality.
- Filters: tag, criterion, score, evaluator type.
- Record inspector: source text, extracted values and each finding's
  evidence side by side.
- Disagreement view: records that pass the deterministic layers but score 0
  or 1 on the rubric, plus records where a human label differs from a rule.
