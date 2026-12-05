# Run report

- Provider: `replay` / `replay of simulated/simulated-extractor-v1`  (prompt v1)
- Documents: **20**; responded: **20**; parsed to JSON: **19**
- Provider errors: **0**; parse failures: **1**

> Responses come from a rule-based simulator with injected faults, not a real LLM.

## Format quirks (tolerated, still reportable)

| Quirk | Count |
|---|---|
| `markdown_fence` | 1 |
| `surrounding_prose` | 1 |

## Items needing attention

| Record | Problem |
|---|---|
| INV-100008 | invalid JSON: Expecting property name enclosed in double quotes |
