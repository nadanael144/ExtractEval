"""Render evaluation_report.md from results.json (a pure function of the results).

Because the report is derived from the same dict that is written to results.json, the report
and the viewer can never disagree. Layout follows docs/spec/quality-rubric.md.
"""
from __future__ import annotations

LAYER_NAMES = {"schema": "Schema", "grounding": "Grounding", "field_match": "Field match", "quality_rubric": "Quality rubric"}
MAX_EVIDENCE_PER_RECORD = 6


def _cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _pct(n: int, total: int) -> str:
    return f"{n} ({n / total:.1%})" if total else f"{n} (-)"


def _table(header: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return lines + [""]


def render_report(results: dict, max_evidence: int = MAX_EVIDENCE_PER_RECORD) -> str:
    total = results["records_total"]
    out = ["# Evaluation report", ""]
    run = results.get("run")
    if run and run["simulated"]:
        out += ["> Responses come from a rule-based simulator with injected faults, not a real LLM.", ""]
    if run:
        out.append(f"- Run: `{run['provider']}` / `{run['model']}`" + (f" (prompt {run['prompt_version']})" if "prompt_version" in run else ""))
    else:
        out.append("- Run provenance: not supplied (pass `--run-manifest` to record it).")
    out.append(f"- Records: **{total}**")
    if "rubric_config" in results:
        out.append(f"- Rubric thresholds: `{results['rubric_config']['file']}` (version {results['rubric_config']['version']})")
    out += ["", "Layers are reported separately and never combined into one score (ADR 0001, D5). "
            f"Percentages use all {total} records as the denominator; a record a layer could not evaluate is counted "
            "under *Not evaluated*, so skipped checks never raise a pass rate.", ""]

    out += ["## Layer results", ""]
    out += _table(["Layer", "Pass", "Partial", "Fail", "Not evaluated"],
                  [[LAYER_NAMES[r["layer"]], *(_pct(r[k], total) for k in ("pass", "partial", "fail", "not_evaluated"))]
                   for r in results["layer_results"]])
    out += ["Per record: **Fail** = any finding scored 0; **Partial** = lowest score is 1; **Pass** = every finding scored 2.", ""]

    out += ["## Field results", ""]
    by = {(r["layer"], r["field"]): r for r in results["field_results"]}
    fields = [r["field"] for r in results["field_results"] if r["layer"] == "field_match"]
    fmt = lambda r: f"{r['score_2']} / {r['score_1']} / {r['score_0']} / {r['not_evaluated']}"
    out += _table(["Field", "Field match: exact / partial / wrong / not evaluated", "Grounding: grounded / partial / ungrounded / not evaluated"],
                  [[f, fmt(by[("field_match", f)]), fmt(by[("grounding", f)])] for f in fields])

    out += ["## Quality rubric by criterion", ""]
    out += _table(["Criterion", "2", "1", "0", "Not evaluated"],
                  [[r["criterion"], *(_pct(r[k], total) for k in ("score_2", "score_1", "score_0", "not_evaluated"))]
                   for r in results["rubric_distribution"]])

    out += ["## Failure classes (what to fix first)", ""]
    if results["failure_classes"]:
        out += _table(["Failure class", "Records", "Findings", "Seen in layers", "Example"],
                      [[c["failure_class"], c["records"], c["findings"],
                        ", ".join(f"{LAYER_NAMES[l['layer']]} ({l['findings']})" for l in c["layers"]),
                        f"{c['example']['record_id']}: {c['example']['evidence']}"] for c in results["failure_classes"]])
        out += ["Ranked by records affected. One defect can appear in several layers (a wrong total is flagged by grounding, "
                "field match and the rubric), so read *Records* as the size of the problem and the layer breakdown as where it is visible. "
                "`UNCLASSIFIED` means a finding below 2 that carries no tag.", ""]
    else:
        out += ["No findings below 2.", ""]

    out += ["## Top tags", ""]
    out += _table(["Tag", "Failure class", "Records", "Findings"],
                  [[t["tag"], t["failure_class"], t["records"], t["findings"]] for t in results["tag_counts"]]) \
        if results["tag_counts"] else ["No tags on findings below 2.", ""]

    out += ["## Disagreement view", ""]
    rubric_only = [d for d in results["disagreements"] if d["kind"] == "RUBRIC_FAILS_DETERMINISTIC_PASSES"]
    labelled = [d for d in results["disagreements"] if d["kind"] == "LABEL_DIFFERS_FROM_RULE"]
    out += ["### Passes every deterministic layer, scores below 2 on the rubric", ""]
    out += _table(["Record", "Criterion", "Rule score", "Evidence"],
                  [[d["record_id"], d["criterion"], d["rule_score"], d["rule_evidence"]] for d in rubric_only]) \
        if rubric_only else ["None: no record passed all three deterministic layers and still scored below 2 on the rubric.", ""]
    out += ["### Human or LLM label differs from the rule score", ""]
    if "agreement" not in results:
        out += ["No labels imported (`--labels`), so this comparison was not run.", ""]
    elif labelled:
        out += _table(["Record", "Criterion", "Rule", "Labeler", "Label", "Label evidence"],
                      [[d["record_id"], d["criterion"], d["rule_score"], d["labeler"], d["label_score"], d["label_evidence"]] for d in labelled])
    else:
        out += ["None. Every imported label equals the rule score on the items both scored.", ""]

    out += ["## Rubric agreement", ""]
    agreement = results.get("agreement")
    if not agreement:
        out += ["Not measured: no human or LLM labels were imported. ADR 0001 (D8) plans a small double-labelled sample; "
                "until one is imported, the rubric rules are unvalidated against people.", ""]
    else:
        out += _table(["Labeler", "Type", "Labels"], [[l["name"], l["evaluator"], l["labels"]] for l in agreement["labelers"]])
        out += _table(["Pair", "Shared items", "Exact agreement", "Kappa", "Weighted kappa"],
                      [[f"{p['a']} vs {p['b']}", p["items"], f"{p['exact_agreement']:.1%}",
                        f"{p['kappa']:.3f}" if "kappa" in p else "undefined",
                        f"{p['weighted_kappa']:.3f}" if "weighted_kappa" in p else "undefined"] for p in agreement["pairs"]])
        notes = [f"- {p['a']} vs {p['b']}: {note}." for p in agreement["pairs"] for note in p["notes"]]
        out += notes + [""] if notes else []
        out += ["Exact agreement is the primary number; kappa corrects for chance but is unstable when most scores are 2.", ""]

    out += ["## Worst examples (with evidence)", ""]
    records = {r["record_id"]: r for r in results["records"]}
    if not results["worst_examples"]:
        out += ["No findings below 2.", ""]
    for ex in results["worst_examples"]:
        failing = ", ".join(LAYER_NAMES[l] for l in ex["failing_layers"]) or "none (partial only)"
        out += [f"### {ex['record_id']}", "", f"Failing layers: {failing}.", ""]
        low = [f for f in records[ex["record_id"]]["findings"] if f["score"] < 2]
        for f in low[:max_evidence]:
            where = f"{f['criterion']}" + (f" / {f['field']}" if "field" in f else "")
            out.append(f"- {LAYER_NAMES[f['layer']]} / {where} (score {f['score']}): {f['evidence']}")
        if len(low) > max_evidence:
            out.append(f"- ... and {len(low) - max_evidence} more findings below 2 for this record (see results.json).")
        out.append("")

    skipped = [(l, [r for r in results["records"] if any(s["layer"] == l for s in r["skipped"])]) for l in
               ("schema", "grounding", "field_match", "quality_rubric")]
    skipped = [(l, rs) for l, rs in skipped if rs]
    out += ["## Skipped checks", ""]
    if skipped:
        out += _table(["Layer", "Skipped checks", "Records"],
                      [[LAYER_NAMES[l], sum(s["layer"] == l for r in rs for s in r["skipped"]), ", ".join(r["record_id"] for r in rs)]
                       for l, rs in skipped])
        out += ["A skipped check emits no finding because its input was unusable (ADR 0003, D4); the reason for each is in results.json.", ""]
    else:
        out += ["None.", ""]
    return "\n".join(out).rstrip("\n") + "\n"
