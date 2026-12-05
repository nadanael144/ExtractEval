// Types mirror contracts/results.schema.json (schema_version 1). The runtime
// check in validate.ts is the source of truth; these only give the UI types.

export type Layer = "schema" | "grounding" | "field_match" | "quality_rubric";
export type Verdict = "pass" | "partial" | "fail" | "not_evaluated";
export type Evaluator = "rule" | "human" | "llm";

export interface Finding {
  record_id: string;
  layer: Layer;
  criterion: string;
  score: 0 | 1 | 2;
  evaluator: Evaluator;
  evidence: string;
  field?: string;
  tags: string[];
}

export interface Skipped { layer: Layer; scope: string; reason: string }
export interface LayerVerdict { layer: Layer; verdict: Verdict }

export interface RecordResult {
  record_id: string;
  source_text?: string;
  extracted?: Record<string, unknown>;
  gold?: Record<string, unknown>;
  response_error?: string;
  parse_error?: string;
  format_quirks: string[];
  layer_verdicts: LayerVerdict[];
  findings: Finding[];
  skipped: Skipped[];
}

export interface LayerResult { layer: Layer; records: number; pass: number; partial: number; fail: number; not_evaluated: number }
export interface Disagreement {
  record_id: string;
  kind: "RUBRIC_FAILS_DETERMINISTIC_PASSES" | "LABEL_DIFFERS_FROM_RULE";
  criterion: string;
  rule_score: number;
  rule_evidence: string;
  labeler?: string;
  label_score?: number;
  label_evidence?: string;
}
export interface FailureClass { failure_class: string; records: number; findings: number; layers: { layer: Layer; findings: number }[] }

export interface Results {
  schema_version: 1;
  run?: { provider: string; model: string; prompt_version?: string; simulated: boolean };
  rubric_config?: { file: string; version: number };
  records_total: number;
  layer_results: LayerResult[];
  field_results: unknown[];
  rubric_distribution: unknown[];
  failure_classes: FailureClass[];
  tag_counts: { tag: string; failure_class: string; records: number; findings: number }[];
  disagreements: Disagreement[];
  agreement?: unknown;
  worst_examples: { record_id: string; failing_layers: Layer[]; findings_score_0: number; findings_score_1: number }[];
  records: RecordResult[];
}
