# Data contracts (Milestone 1)

All contracts live in `contracts/` and are checked by tests.

| File | Purpose |
|---|---|
| `record.schema.json` | Shape of one invoice record |
| `finding.schema.json` | Shape of one evaluator verdict (all layers) |
| `taxonomy.json` | Ingest reason codes, failure classes, rubric criteria, review tags |
| `results.schema.json` | Shape of `results.json`: analysis counts and every record with its findings (report and viewer input) |

## Invoice record

All fields are required; unknown fields are rejected.

| Field | Type | Rule |
|---|---|---|
| `invoice_id` | string | `INV-` plus 6 digits |
| `vendor_name` | string | 2-120 characters |
| `invoice_date` | string | real calendar date, `YYYY-MM-DD` |
| `due_date` | string | real calendar date, `YYYY-MM-DD` |
| `currency` | string | `USD`, `EUR`, `GBP`, `EGP` (case-sensitive) |
| `subtotal`, `tax_amount`, `total` | number | 0 to 10,000,000 |

Business rules (run only on structurally valid rows):
- `total` equals `subtotal + tax_amount` within 0.01
- `due_date` is not before `invoice_date`

## Ingestion behavior

1. A loader reads CSV, JSONL, JSON array or XLSX and yields rows. It never
   raises on bad data.
2. CSV cells become numbers only where the contract says number. `nan` and
   `inf` are rejected. Empty cells count as missing fields.
3. Invalid UTF-8 bytes are replaced, and only the affected rows are
   quarantined as `ENCODING_ERROR`.
4. Each row is validated, then checked for duplicate IDs across all input
   files. Only accepted rows claim an ID.
5. Output goes to the `--out` folder: `accepted.jsonl`, `quarantine.jsonl`,
   `ingest_report.json`, `ingest_report.md`.

## Reason codes

| Code | When |
|---|---|
| `MISSING_FIELD` | required field absent or empty |
| `WRONG_TYPE` | value has the wrong type (for example text in a number field) |
| `INVALID_FORMAT` | bad pattern, length, or impossible date |
| `OUT_OF_RANGE` | number below minimum or above maximum |
| `ENUM_VIOLATION` | value not in the allowed list |
| `UNKNOWN_FIELD` | field not in the contract |
| `DUPLICATE_ID` | `invoice_id` already accepted earlier |
| `BUSINESS_RULE_TOTAL_MISMATCH` | totals do not add up |
| `BUSINESS_RULE_DATE_ORDER` | due date before invoice date |
| `ENCODING_ERROR` | source bytes were not valid UTF-8 |
| `MALFORMED_ROW` | CSV row has the wrong number of columns |
| `PARSE_ERROR` | JSON line or file could not be parsed |

## Quarantine entry

```json
{"source": "invoices_malformed.csv", "line": 5, "reason_codes": ["MISSING_FIELD"],
 "issues": [{"code": "MISSING_FIELD", "field": "vendor_name", "message": "required field is missing"}],
 "raw": {"invoice_id": "INV-100007"}}
```

`line` is the file line for CSV and JSONL, the sheet row for XLSX, and the
1-based item index for JSON arrays.

## Seeded test data

`python -m extracteval generate-data` writes a clean set (20 rows, CSV and
JSONL) and a malformed CSV with 6 good rows and 11 bad rows. Expected reason
codes per line are in `data/malformed/expected.json`. A test checks that the
committed files match generator output byte for byte.

## Known limitations

- Money is stored as float with a 0.01 tolerance. Decimal is the better type
  and is a candidate for a later ADR.
- Records are flat; line items come later.
- The package reads `contracts/` from the repository, so run it from a
  checkout or with `pip install -e .`.
