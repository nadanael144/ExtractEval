# Ingestion report

- Sources: `data/malformed/invoices_malformed.csv`
- Rows read: **17**
- Accepted: **6**
- Quarantined: **11** (64.7%)

## Quarantine reasons

| Reason code | Rows |
|---|---|
| `BUSINESS_RULE_DATE_ORDER` | 1 |
| `BUSINESS_RULE_TOTAL_MISMATCH` | 1 |
| `DUPLICATE_ID` | 1 |
| `ENCODING_ERROR` | 1 |
| `ENUM_VIOLATION` | 1 |
| `INVALID_FORMAT` | 2 |
| `MALFORMED_ROW` | 1 |
| `MISSING_FIELD` | 1 |
| `OUT_OF_RANGE` | 1 |
| `WRONG_TYPE` | 1 |

## Quarantined rows

| Source line | Codes | First issue |
|---|---|---|
| invoices_malformed.csv:4 | MISSING_FIELD | vendor_name: required field is missing |
| invoices_malformed.csv:5 | WRONG_TYPE | total: expected number, got str |
| invoices_malformed.csv:6 | INVALID_FORMAT | invoice_date: '2026-13-45' is not a valid YYYY-MM-DD date |
| invoices_malformed.csv:7 | DUPLICATE_ID | invoice_id: already accepted at data/malformed/invoices_malformed.csv:2 |
| invoices_malformed.csv:8 | BUSINESS_RULE_TOTAL_MISMATCH | total: total 5268.32 != subtotal + tax_amount (5258.32) |
| invoices_malformed.csv:9 | BUSINESS_RULE_DATE_ORDER | due_date: due_date 2026-02-25 is before invoice_date 2026-03-02 |
| invoices_malformed.csv:10 | ENUM_VIOLATION | currency: 'XYZ' not in ['USD', 'EUR', 'GBP', 'EGP'] |
| invoices_malformed.csv:11 | OUT_OF_RANGE | subtotal: -50.0 is below minimum 0 |
| invoices_malformed.csv:12 | INVALID_FORMAT | invoice_id: does not match pattern ^INV-[0-9]{6}$ |
| invoices_malformed.csv:13 | ENCODING_ERROR | vendor_name: contains U+FFFD: source bytes were not valid UTF-8 |
| invoices_malformed.csv:14 | MALFORMED_ROW | $: row does not have 8 columns |
