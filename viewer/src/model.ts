// Pure view logic: filters, failure and disagreement views, source highlighting.
// No DOM here, so it is unit-tested directly.

import type { Disagreement, Evaluator, Finding, Layer, RecordResult, Results } from "./types.js";

export const LAYERS: readonly Layer[] = ["schema", "grounding", "field_match", "quality_rubric"];
export const LAYER_LABELS: Record<Layer, string> = {
  schema: "Schema",
  grounding: "Grounding",
  field_match: "Field match",
  quality_rubric: "Quality",
};

export type ViewName = "all" | "failures" | "disagreements";

export interface Filter {
  view: ViewName;
  layers: ReadonlySet<Layer>; // empty = all layers
  tag: string;                // "" = any
  criterion: string;          // "" = any
  score: "" | "0" | "1" | "2";
  evaluator: "" | Evaluator;
  query: string;              // matches record id or finding evidence/field, case-insensitive
}

export const emptyFilter = (): Filter => ({
  view: "all", layers: new Set(), tag: "", criterion: "", score: "", evaluator: "", query: "",
});

export function findingFiltersActive(f: Filter): boolean {
  return f.layers.size > 0 || f.tag !== "" || f.criterion !== "" || f.score !== "" || f.evaluator !== "" || f.query.trim() !== "";
}

export function findingMatches(finding: Finding, f: Filter): boolean {
  if (f.layers.size > 0 && !f.layers.has(finding.layer)) return false;
  if (f.tag !== "" && !finding.tags.includes(f.tag)) return false;
  if (f.criterion !== "" && finding.criterion !== f.criterion) return false;
  if (f.score !== "" && String(finding.score) !== f.score) return false;
  if (f.evaluator !== "" && finding.evaluator !== f.evaluator) return false;
  return true;
}

export const isFailure = (r: RecordResult): boolean =>
  r.response_error !== undefined || r.parse_error !== undefined || r.findings.some((x) => x.score < 2);

/** Failure view: any failure, or with layer chips on, a finding below 2 inside those layers. */
function failsInLayers(r: RecordResult, layers: ReadonlySet<Layer>): boolean {
  if (layers.size === 0) return isFailure(r);
  return r.findings.some((x) => layers.has(x.layer) && x.score < 2);
}

export function disagreementsByRecord(results: Results): Map<string, Disagreement[]> {
  const map = new Map<string, Disagreement[]>();
  for (const d of results.disagreements) {
    const list = map.get(d.record_id) ?? [];
    list.push(d);
    map.set(d.record_id, list);
  }
  return map;
}

/** Findings of one record that pass the finding-level filters. */
export function visibleFindings(r: RecordResult, f: Filter): Finding[] {
  return r.findings.filter((x) => findingMatches(x, f));
}

function queryHits(r: RecordResult, q: string): boolean {
  const needle = q.trim().toLowerCase();
  if (needle === "") return true;
  if (r.record_id.toLowerCase().includes(needle)) return true;
  return r.findings.some((x) => x.evidence.toLowerCase().includes(needle) || (x.field ?? "").toLowerCase().includes(needle));
}

/** Records for the list: view first, then finding filters (record must have a matching finding). */
export function filterRecords(results: Results, f: Filter): RecordResult[] {
  const dis = disagreementsByRecord(results);
  const hasFindingFilter = f.layers.size > 0 || f.tag !== "" || f.criterion !== "" || f.score !== "" || f.evaluator !== "";
  return results.records.filter((r) => {
    if (f.view === "failures" && !failsInLayers(r, f.layers)) return false;
    if (f.view === "disagreements" && !dis.has(r.record_id)) return false;
    if (hasFindingFilter && !r.findings.some((x) => findingMatches(x, f))) return false;
    return queryHits(r, f.query);
  });
}

export interface Facets { tags: string[]; criteria: string[]; evaluators: Evaluator[] }

export function facets(results: Results): Facets {
  const tags = new Set<string>();
  const criteria = new Set<string>();
  const evaluators = new Set<Evaluator>();
  for (const r of results.records) {
    for (const x of r.findings) {
      criteria.add(x.criterion);
      evaluators.add(x.evaluator);
      x.tags.forEach((t) => tags.add(t));
    }
  }
  return { tags: [...tags].sort(), criteria: [...criteria].sort(), evaluators: [...evaluators].sort() };
}

export function viewCounts(results: Results): Record<ViewName, number> {
  const dis = disagreementsByRecord(results);
  return {
    all: results.records.length,
    failures: results.records.filter(isFailure).length,
    disagreements: results.records.filter((r) => dis.has(r.record_id)).length,
  };
}

/** Lowest score per field across a record's findings (undefined = no finding for the field). */
export function fieldScores(r: RecordResult): Map<string, number> {
  const out = new Map<string, number>();
  for (const x of r.findings) {
    if (x.field === undefined) continue;
    out.set(x.field, Math.min(out.get(x.field) ?? 2, x.score));
  }
  return out;
}

export interface Span { start: number; end: number; field: string }

/** Where extracted values occur verbatim in the source (first occurrence, longest first, no overlaps). */
export function findSpans(source: string, extracted: Record<string, unknown> | undefined): Span[] {
  if (!extracted) return [];
  const candidates: Span[] = [];
  for (const [field, value] of Object.entries(extracted)) {
    if (typeof value !== "string" && typeof value !== "number") continue;
    const text = String(value);
    if (text === "") continue;
    const start = source.indexOf(text);
    if (start >= 0) candidates.push({ start, end: start + text.length, field });
  }
  candidates.sort((a, b) => (b.end - b.start) - (a.end - a.start) || a.start - b.start);
  const kept: Span[] = [];
  for (const c of candidates) {
    if (!kept.some((k) => c.start < k.end && k.start < c.end)) kept.push(c);
  }
  return kept.sort((a, b) => a.start - b.start);
}

export function formatValue(v: unknown): string {
  if (v === undefined) return "";
  return typeof v === "string" ? v : JSON.stringify(v);
}
