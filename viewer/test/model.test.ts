import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";
import { assertResults, validate, type JsonSchema } from "../src/validate.js";
import { emptyFilter, facets, fieldScores, filterRecords, findSpans, viewCounts, visibleFindings } from "../src/model.js";
import type { Results } from "../src/types.js";

// dist/test/model.test.js -> repo root is three levels up.
const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const schema = JSON.parse(readFileSync(resolve(root, "contracts/results.schema.json"), "utf8")) as JsonSchema;
const load = (): Results => JSON.parse(readFileSync(resolve(root, "docs/reports/results_simulated_v1.json"), "utf8")) as Results;

test("committed sample results.json satisfies the contract", () => {
  assert.deepEqual(validate(load(), schema), []);
});

test("contract violations are rejected with a readable message", () => {
  const bad = load() as unknown as Record<string, unknown>;
  delete bad["records_total"];
  assert.throws(() => assertResults(bad, schema), /missing required property 'records_total'/);
  const extra = { ...load(), blended_score: 0.9 };
  assert.throws(() => assertResults(extra, schema), /unexpected property 'blended_score'/);
});

test("failures view keeps exactly the records with a finding below 2 or an error", () => {
  const r = load();
  const failures = filterRecords(r, { ...emptyFilter(), view: "failures" });
  assert.ok(failures.length > 0 && failures.length < r.records.length);
  assert.equal(failures.length, viewCounts(r).failures);
  for (const rec of failures) assert.ok(rec.findings.some((f) => f.score < 2) || rec.parse_error || rec.response_error);
});

test("failures view with a layer chip keeps only records failing inside that layer", () => {
  const r = load();
  const layers = new Set(["grounding"] as const);
  const rows = filterRecords(r, { ...emptyFilter(), view: "failures", layers });
  assert.ok(rows.length > 0 && rows.length < filterRecords(r, { ...emptyFilter(), view: "failures" }).length);
  for (const rec of rows) assert.ok(rec.findings.some((x) => x.layer === "grounding" && x.score < 2));
});

test("layer, tag, criterion, score and evaluator filters narrow records and findings", () => {
  const r = load();
  const f = facets(r);
  assert.ok(f.tags.length > 0 && f.criteria.length > 0);
  const tag = f.tags[0] as string;
  const byTag = filterRecords(r, { ...emptyFilter(), tag });
  assert.ok(byTag.length > 0);
  for (const rec of byTag) assert.ok(rec.findings.some((x) => x.tags.includes(tag)));
  const rec = byTag[0]!;
  assert.ok(visibleFindings(rec, { ...emptyFilter(), tag }).every((x) => x.tags.includes(tag)));
  const grounded = filterRecords(r, { ...emptyFilter(), layers: new Set(["grounding"]), score: "0" });
  for (const g of grounded) assert.ok(g.findings.some((x) => x.layer === "grounding" && x.score === 0));
  assert.equal(filterRecords(r, { ...emptyFilter(), evaluator: "human" }).length, 0);
});

test("disagreements view lists exactly the records named in results.disagreements", () => {
  const r = load();
  assert.equal(filterRecords(r, { ...emptyFilter(), view: "disagreements" }).length, new Set(r.disagreements.map((d) => d.record_id)).size);
  const withD: Results = { ...r, disagreements: [{ record_id: "INV-100002", kind: "RUBRIC_FAILS_DETERMINISTIC_PASSES", criterion: "R1_X", rule_score: 1, rule_evidence: "e" }] };
  assert.deepEqual(filterRecords(withD, { ...emptyFilter(), view: "disagreements" }).map((x) => x.record_id), ["INV-100002"]);
});

test("search matches record id, field and evidence, case-insensitively", () => {
  const r = load();
  assert.deepEqual(filterRecords(r, { ...emptyFilter(), query: "inv-100003" }).map((x) => x.record_id), ["INV-100003"]);
  assert.ok(filterRecords(r, { ...emptyFilter(), query: "NOT APPEAR IN THE SOURCE" }).length > 0);
  assert.equal(filterRecords(r, { ...emptyFilter(), query: "zzzz-no-such-text" }).length, 0);
});

test("fieldScores takes the lowest score per field", () => {
  const rec = load().records.find((x) => x.record_id === "INV-100004")!;
  const scores = fieldScores(rec);
  assert.equal(scores.get("due_date"), 0);
});

test("findSpans marks verbatim values, longest first, without overlaps", () => {
  const src = "Invoice No: INV-1\nTotal: 12.5\nSubtotal: 12.5";
  const spans = findSpans(src, { invoice_id: "INV-1", total: 12.5, subtotal: 12.5, missing: "nope", obj: { a: 1 } });
  assert.equal(spans.length, 2); // the second 12.5 field overlaps the first occurrence and is dropped
  assert.equal(src.slice(spans[0]!.start, spans[0]!.end), "INV-1");
  assert.deepEqual(findSpans(src, undefined), []);
});
