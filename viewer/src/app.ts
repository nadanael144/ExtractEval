// Browser entry. Renders with textContent only (never innerHTML), so
// evidence and source text from results.json cannot inject markup.

import { assertResults, type JsonSchema } from "./validate.js";
import {
  LAYERS, LAYER_LABELS, emptyFilter, facets, fieldScores, filterRecords, findSpans, findingFiltersActive,
  formatValue, disagreementsByRecord, viewCounts, visibleFindings, type Filter, type ViewName,
} from "./model.js";
import type { Layer, RecordResult, Results, Verdict } from "./types.js";

const SCHEMA_URL = "../contracts/results.schema.json";
const DEFAULT_RESULTS_URL = "../docs/reports/results_simulated_v1.json";

type Child = Node | string | null | undefined | false;

function h<K extends keyof HTMLElementTagNameMap>(
  tag: K, attrs: Record<string, string> = {}, ...children: Child[]
): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  for (const c of children) if (c) el.append(c);
  return el;
}

const VERDICT_LABEL: Record<Verdict, string> = { pass: "pass", partial: "partial", fail: "fail", not_evaluated: "n/e" };

function chip(text: string, cls: string, title?: string): HTMLElement {
  return h("span", { class: `chip ${cls}`, ...(title ? { title } : {}) }, text);
}

class Viewer {
  private filter: Filter = emptyFilter();
  private selected: string | undefined;

  constructor(private results: Results, private root: HTMLElement) {}

  render(): void {
    const f = facets(this.results);
    const shown = filterRecords(this.results, this.filter);
    if (this.selected === undefined || !shown.some((r) => r.record_id === this.selected)) this.selected = shown[0]?.record_id;
    const sel = this.results.records.find((r) => r.record_id === this.selected);
    this.root.replaceChildren(
      this.header(),
      this.layerSummary(),
      this.controls(f),
      h("div", { class: "split" }, this.list(shown), this.inspector(sel)),
    );
  }

  private header(): HTMLElement {
    const run = this.results.run;
    const bits = [`${this.results.records_total} records`];
    if (run) bits.push(`${run.provider} / ${run.model}`, run.simulated ? "simulated" : "live");
    if (run?.prompt_version) bits.push(`prompt ${run.prompt_version}`);
    return h("header", {}, h("h1", {}, "ExtractEval results"), h("p", { class: "muted" }, bits.join(" · ")));
  }

  // Layers are reported separately; there is deliberately no combined score.
  private layerSummary(): HTMLElement {
    const rows = this.results.layer_results.map((l) =>
      h("tr", {}, h("th", {}, LAYER_LABELS[l.layer]), h("td", {}, String(l.pass)), h("td", {}, String(l.partial)),
        h("td", {}, String(l.fail)), h("td", {}, String(l.not_evaluated))));
    return h("table", { class: "layers" },
      h("thead", {}, h("tr", {}, h("th", {}, "Layer (records)"), h("th", {}, "pass"), h("th", {}, "partial"), h("th", {}, "fail"), h("th", {}, "n/e"))),
      h("tbody", {}, ...rows));
  }

  private controls(f: ReturnType<typeof facets>): HTMLElement {
    const counts = viewCounts(this.results);
    const views: [ViewName, string][] = [["all", "All"], ["failures", "Failures"], ["disagreements", "Disagreements"]];
    const tabs = views.map(([name, label]) => {
      const b = h("button", { type: "button", class: `tab${this.filter.view === name ? " on" : ""}`, "aria-pressed": String(this.filter.view === name) }, `${label} (${counts[name]})`);
      b.addEventListener("click", () => { this.filter = { ...this.filter, view: name }; this.render(); });
      return b;
    });
    const layerChips = LAYERS.map((layer) => {
      const on = this.filter.layers.has(layer);
      const b = h("button", { type: "button", class: `chip toggle${on ? " on" : ""}`, "aria-pressed": String(on) }, LAYER_LABELS[layer]);
      b.addEventListener("click", () => {
        const next = new Set(this.filter.layers);
        if (on) next.delete(layer); else next.add(layer);
        this.filter = { ...this.filter, layers: next };
        this.render();
      });
      return b;
    });
    const select = (label: string, value: string, options: string[], set: (v: string) => void): HTMLElement => {
      const s = h("select", { "aria-label": label }, h("option", { value: "" }, `${label}: any`), ...options.map((o) => h("option", { value: o }, o)));
      s.value = value;
      s.addEventListener("change", () => { set(s.value); this.render(); });
      return s;
    };
    const search = h("input", { type: "search", placeholder: "record id, field or evidence", "aria-label": "Search", value: this.filter.query });
    search.addEventListener("input", () => {
      this.filter = { ...this.filter, query: search.value };
      this.render();
      const again = this.root.querySelector<HTMLInputElement>("input[type=search]");
      again?.focus();
      again?.setSelectionRange(search.value.length, search.value.length);
    });
    const clear = h("button", { type: "button", class: "link" }, "Clear filters");
    clear.addEventListener("click", () => { this.filter = { ...emptyFilter(), view: this.filter.view }; this.render(); });
    return h("section", { class: "controls" },
      h("div", { class: "row" }, ...tabs),
      h("div", { class: "row" }, ...layerChips),
      h("div", { class: "row" },
        select("Tag", this.filter.tag, f.tags, (v) => { this.filter = { ...this.filter, tag: v }; }),
        select("Criterion", this.filter.criterion, f.criteria, (v) => { this.filter = { ...this.filter, criterion: v }; }),
        select("Score", this.filter.score, ["0", "1", "2"], (v) => { this.filter = { ...this.filter, score: v as Filter["score"] }; }),
        select("Evaluator", this.filter.evaluator, f.evaluators, (v) => { this.filter = { ...this.filter, evaluator: v as Filter["evaluator"] }; }),
        search,
        findingFiltersActive(this.filter) ? clear : null),
    );
  }

  private verdictChips(r: RecordResult): HTMLElement {
    const byLayer = new Map(r.layer_verdicts.map((v) => [v.layer, v.verdict] as const));
    return h("span", { class: "verdicts" }, ...LAYERS.map((layer) => {
      const v = byLayer.get(layer) ?? "not_evaluated";
      return chip(LAYER_LABELS[layer].slice(0, 1), `v-${v}`, `${LAYER_LABELS[layer]}: ${VERDICT_LABEL[v]}`);
    }));
  }

  private list(shown: RecordResult[]): HTMLElement {
    const dis = disagreementsByRecord(this.results);
    const items = shown.map((r) => {
      const b = h("button", { type: "button", class: `item${r.record_id === this.selected ? " on" : ""}`, "aria-current": String(r.record_id === this.selected) },
        h("span", { class: "id" }, r.record_id), this.verdictChips(r), dis.has(r.record_id) ? chip("disagrees", "dis") : null);
      b.addEventListener("click", () => { this.selected = r.record_id; this.render(); });
      return h("li", {}, b);
    });
    return h("nav", { class: "list", "aria-label": "Records" },
      h("p", { class: "muted" }, `${shown.length} of ${this.results.records.length} records`),
      shown.length === 0 ? h("p", {}, "No records match these filters.") : h("ul", {}, ...items));
  }

  private inspector(r: RecordResult | undefined): HTMLElement {
    if (!r) return h("main", { class: "inspector" }, h("p", { class: "muted" }, "Select a record."));
    const findings = visibleFindings(r, this.filter);
    const scores = fieldScores(r);
    const dis = disagreementsByRecord(this.results).get(r.record_id) ?? [];
    return h("main", { class: "inspector" },
      h("h2", {}, r.record_id, " ", this.verdictChips(r)),
      r.response_error !== undefined ? h("p", { class: "err" }, `Response error: ${r.response_error}`) : null,
      r.parse_error !== undefined ? h("p", { class: "err" }, `Parse error: ${r.parse_error}`) : null,
      r.format_quirks.length > 0 ? h("p", { class: "muted" }, `Format quirks: ${r.format_quirks.join(", ")}`) : null,
      h("section", {}, h("h3", {}, "Source text"), this.source(r)),
      h("section", {}, h("h3", {}, "Extracted fields"), this.fields(r, scores)),
      dis.length > 0 ? h("section", {}, h("h3", {}, "Disagreements"), h("ul", {}, ...dis.map((d) =>
        h("li", {}, `${d.criterion}: rule scored ${d.rule_score} (${d.rule_evidence})` +
          (d.label_score !== undefined ? `; ${d.labeler ?? "labeler"} scored ${d.label_score}${d.label_evidence ? ` (${d.label_evidence})` : ""}` : "") +
          ` [${d.kind}]`)))) : null,
      h("section", {}, h("h3", {}, `Findings (${findings.length} of ${r.findings.length})`), this.findingList(findings)),
      r.skipped.length > 0 ? h("section", {}, h("h3", {}, "Skipped checks"), h("ul", {}, ...r.skipped.map((s) =>
        h("li", {}, `${LAYER_LABELS[s.layer]} / ${s.scope}: ${s.reason}`)))) : null,
    );
  }

  private source(r: RecordResult): HTMLElement {
    const text = r.source_text;
    if (text === undefined) return h("p", { class: "muted" }, "No source text in results.json.");
    const pre = h("pre", { class: "source" });
    let pos = 0;
    for (const s of findSpans(text, r.extracted)) {
      pre.append(text.slice(pos, s.start), h("mark", { title: s.field }, text.slice(s.start, s.end)));
      pos = s.end;
    }
    pre.append(text.slice(pos));
    return pre;
  }

  private fields(r: RecordResult, scores: Map<string, number>): HTMLElement {
    const names = [...new Set([...Object.keys(r.extracted ?? {}), ...Object.keys(r.gold ?? {})])].sort();
    if (names.length === 0) return h("p", { class: "muted" }, "No extracted values (see errors above).");
    const rows = names.map((n) => {
      const s = scores.get(n);
      const differs = r.gold !== undefined && formatValue(r.gold[n]) !== formatValue(r.extracted?.[n]);
      return h("tr", { class: differs ? "differs" : "" },
        h("th", {}, n), h("td", {}, formatValue(r.extracted?.[n])), h("td", {}, formatValue(r.gold?.[n])),
        h("td", {}, s === undefined ? "" : chip(`worst ${s}`, `s-${s}`)));
    });
    return h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Field"), h("th", {}, "Extracted"), h("th", {}, "Gold"), h("th", {}, "Findings"))), h("tbody", {}, ...rows));
  }

  private findingList(findings: ReturnType<typeof visibleFindings>): HTMLElement {
    if (findings.length === 0) return h("p", { class: "muted" }, "No findings match the filters.");
    return h("ul", { class: "findings" }, ...findings.map((x) =>
      h("li", {},
        chip(String(x.score), `s-${x.score}`, "score"), " ", chip(LAYER_LABELS[x.layer], "layer"), " ",
        h("strong", {}, x.criterion), x.field ? ` (${x.field})` : "", " ", chip(x.evaluator, "ev"),
        ...x.tags.map((t) => chip(t, "tag")),
        h("div", { class: "evidence" }, x.evidence))));
  }
}

async function fetchJson(url: string): Promise<unknown> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  return res.json();
}

export function show(root: HTMLElement, results: Results): void {
  new Viewer(results, root).render();
}

async function main(): Promise<void> {
  const root = document.getElementById("app");
  if (!root) return;
  const fail = (msg: string): void => root.replaceChildren(h("p", { class: "err", role: "alert" }, msg));
  let schema: JsonSchema;
  try { schema = (await fetchJson(SCHEMA_URL)) as JsonSchema; } catch (e) { fail(`Cannot load the contract: ${(e as Error).message}. Serve the repo root (npm run serve).`); return; }

  const load = (value: unknown): void => {
    try { assertResults(value, schema); } catch (e) { fail((e as Error).message); return; }
    show(root, value as Results);
  };

  const params = new URLSearchParams(location.search);
  const url = params.get("results") ?? DEFAULT_RESULTS_URL;
  const picker = document.getElementById("file") as HTMLInputElement | null;
  picker?.addEventListener("change", async () => {
    const file = picker.files?.[0];
    if (!file) return;
    try { load(JSON.parse(await file.text())); } catch (e) { fail(`Not valid JSON: ${(e as Error).message}`); }
  });
  try { load(await fetchJson(url)); } catch (e) { fail(`Cannot load ${url}: ${(e as Error).message}. Choose a results.json file instead.`); }
}

if (typeof document !== "undefined") void main();
