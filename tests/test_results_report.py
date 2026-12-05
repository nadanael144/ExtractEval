import copy
import json
import unittest

from evalhelpers import GOOD, GOOD_SOURCE, answer_key, fixture_evaluations, replay_inputs
from extracteval.analysis import ResultsError, build_results, render_report
from extracteval.analysis.labels import Labeler
from extracteval.contracts import load_schema, load_taxonomy
from extracteval.evaluators import EvalInput, evaluate_record, make_finding
from extracteval.runner.providers import FAULT_KINDS
from extracteval.schema import unsupported_keywords, validate_instance

MANIFEST = {"rubric_config": {"source": "config/rubric_config.json", "version": 1}}
RUN = {"provider": "replay", "model": "replay of simulated/simulated-extractor-v1", "prompt_version": "v1", "simulated": True}


def fixture_results(labelers=None, run=RUN, top=5):
    evals = fixture_evaluations()
    inputs = replay_inputs()
    findings = [f for e in evals.values() for f in e.findings]
    skips = [(e.record_id, s) for e in evals.values() for s in e.skipped]
    return build_results(inputs, findings, skips, MANIFEST, labelers, run, top)


def evaluate_inputs(inputs):
    evals = [evaluate_record(i) for i in inputs]
    return ([f for e in evals for f in e.findings], [(e.record_id, s) for e in evals for s in e.skipped])


class ResultsContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = fixture_results()
        cls.schema = load_schema("results")

    def test_results_satisfy_the_contract_and_the_contract_uses_only_supported_keywords(self):
        self.assertEqual(unsupported_keywords(self.schema), [])
        self.assertEqual(validate_instance(self.results, self.schema), [])

    def test_embedded_finding_shape_has_not_drifted_from_finding_schema(self):
        embedded = self.schema["properties"]["records"]["items"]["properties"]["findings"]["items"]
        finding = load_schema("finding")
        for key in ("type", "additionalProperties", "required", "properties"):
            self.assertEqual(embedded[key], finding[key], key)

    def test_enums_match_the_taxonomy(self):
        classes = set(load_taxonomy()["failure_classes"]) | {"UNCLASSIFIED"}
        props = self.schema["properties"]
        self.assertEqual(set(props["failure_classes"]["items"]["properties"]["failure_class"]["enum"]), classes)
        self.assertEqual(set(props["tag_counts"]["items"]["properties"]["failure_class"]["enum"]), classes)
        self.assertEqual(set(props["layer_results"]["items"]["properties"]["layer"]["enum"]),
                         set(load_schema("finding")["properties"]["layer"]["enum"]))

    def test_contract_rejects_broken_results(self):
        def broken(mutate):
            r = copy.deepcopy(self.results)
            mutate(r)
            return validate_instance(r, self.schema)
        cases = {
            "missing required": lambda r: r.pop("layer_results"),
            "unknown top-level key": lambda r: r.update(overall_score=0.9),
            "negative count": lambda r: r["layer_results"][0].update({"pass": -1}),
            "bad verdict": lambda r: r["records"][0]["layer_verdicts"][0].update(verdict="great"),
            "bad failure class": lambda r: r["failure_classes"][0].update(failure_class="MADE_UP"),
            "invalid embedded finding": lambda r: r["records"][0]["findings"][0].update(score=7),
            "unsupported schema_version": lambda r: r.update(schema_version=2),
            "null instead of omission": lambda r: r["records"][0].update(gold=None),
            "unknown layer": lambda r: r["layer_results"][0].update(layer="vibes"),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                self.assertNotEqual(broken(mutate), [], name)

    def test_every_top_level_key_is_documented_in_the_report_spec(self):
        from evalhelpers import ROOT
        spec = (ROOT / "docs/spec/evaluation-report.md").read_text()
        for key in self.schema["properties"]:
            self.assertIn(f"`{key}`", spec, f"{key} is not documented in docs/spec/evaluation-report.md")
        self.assertIn("results.schema.json", (ROOT / "docs/spec/data-contracts.md").read_text())

    def test_there_is_no_combined_score_anywhere(self):
        text = json.dumps(self.results).lower()
        for banned in ("overall", "total_score", "weighted", "blended", "composite"):
            self.assertNotIn(banned, text)
        self.assertEqual({r["layer"] for r in self.results["layer_results"]},
                         {"schema", "grounding", "field_match", "quality_rubric"})


class ResultsContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = fixture_results()

    def test_internal_consistency(self):
        r = self.results
        self.assertEqual((r["records_total"], len(r["records"])), (20, 20))
        for row in r["layer_results"]:
            self.assertEqual(row["pass"] + row["partial"] + row["fail"] + row["not_evaluated"], 20)
            counted = {v: sum(any(lv["layer"] == row["layer"] and lv["verdict"] == v for lv in rec["layer_verdicts"]) for rec in r["records"])
                       for v in ("pass", "partial", "fail", "not_evaluated")}
            self.assertEqual(counted, {k: row[k] for k in counted})
        for row in r["rubric_distribution"]:
            self.assertEqual(row["score_2"] + row["score_1"] + row["score_0"] + row["not_evaluated"], 20)
        ids = {rec["record_id"] for rec in r["records"]}
        self.assertTrue({w["record_id"] for w in r["worst_examples"]} <= ids)
        for c in r["failure_classes"]:
            self.assertLessEqual(c["records"], 20)
            self.assertEqual(c["findings"], sum(l["findings"] for l in c["layers"]))
        self.assertEqual(sum(len(rec["findings"]) for rec in r["records"]),
                         sum(len(e.findings) for e in fixture_evaluations().values()))

    def test_provenance_and_config_are_recorded(self):
        self.assertTrue(self.results["run"]["simulated"])
        self.assertEqual(self.results["rubric_config"], {"file": "config/rubric_config.json", "version": 1})
        self.assertNotIn("agreement", self.results)  # no labels imported, nothing invented
        self.assertNotIn("run", fixture_results(run=None))

    def test_records_carry_what_the_viewer_needs_but_never_the_answer_key(self):
        rec = {r["record_id"]: r for r in self.results["records"]}
        self.assertIn("Invoice No: INV-100001", rec["INV-100001"]["source_text"])
        self.assertEqual(rec["INV-100001"]["gold"]["vendor_name"], "Delta Office Systems")
        self.assertIn("extracted", rec["INV-100001"])
        truncated = next(r for r, f in answer_key().items() if f == "truncated_json")
        self.assertNotIn("extracted", rec[truncated])
        self.assertIn("parse_error", rec[truncated])
        text = json.dumps(self.results)
        for fault in FAULT_KINDS:
            self.assertNotIn(fault, text, "the injected-fault answer key leaked into results")
        self.assertNotIn("injected_fault", text)

    def test_quirks_and_skips_are_visible_per_record(self):
        key = {f: r for r, f in answer_key().items()}
        rec = {r["record_id"]: r for r in self.results["records"]}
        self.assertEqual(rec[key["markdown_fenced"]]["format_quirks"], ["markdown_fence"])
        self.assertEqual({s["layer"] for s in rec[key["truncated_json"]]["skipped"]}, {"schema", "grounding", "quality_rubric"})

    def test_top_limits_worst_examples(self):
        self.assertEqual(len(fixture_results(top=2)["worst_examples"]), 2)

    def test_output_is_deterministic(self):
        self.assertEqual(json.dumps(fixture_results(), sort_keys=True), json.dumps(fixture_results(), sort_keys=True))


class DisagreementEndToEndTests(unittest.TestCase):
    def make(self):
        # Output equals gold, every value is in the source, schema is valid, but a 10% tax rate is unusual (R1 = 1).
        record = {**GOOD, "tax_amount": 10.0, "total": 110.0}
        source = GOOD_SOURCE.replace("Tax: 14.00", "Tax: 10.00").replace("Total Due: 114.00", "Total Due: 110.00")
        return EvalInput("INV-100001", source, record, gold=dict(record))

    def test_rubric_only_failure_appears_in_the_disagreement_view_and_the_report(self):
        inp = self.make()
        findings, skips = evaluate_inputs([inp])
        results = build_results([inp], findings, skips)
        self.assertEqual(validate_instance(results, load_schema("results")), [])
        rows = [d for d in results["disagreements"] if d["kind"] == "RUBRIC_FAILS_DETERMINISTIC_PASSES"]
        self.assertEqual([(d["record_id"], d["criterion"], d["rule_score"]) for d in rows], [("INV-100001", "R1_VALUE_PLAUSIBILITY", 1)])
        self.assertIn("10.00%", rows[0]["rule_evidence"])
        verdicts = {v["layer"]: v["verdict"] for v in results["records"][0]["layer_verdicts"]}
        self.assertEqual((verdicts["schema"], verdicts["grounding"], verdicts["field_match"], verdicts["quality_rubric"]),
                         ("pass", "pass", "pass", "partial"))
        report = render_report(results)
        self.assertIn("| INV-100001 | R1_VALUE_PLAUSIBILITY | 1 |", report)
        self.assertNotIn("None: no record passed", report)

    def test_label_disagreement_is_added_when_labels_are_imported(self):
        inp = self.make()
        findings, skips = evaluate_inputs([inp])
        ann = Labeler("ann", "human")
        ann.items[("INV-100001", "R1_VALUE_PLAUSIBILITY")] = make_finding(
            "INV-100001", "quality_rubric", "R1_VALUE_PLAUSIBILITY", 2, "10% is fine here", evaluator="human")
        results = build_results([inp], findings, skips, labelers=[ann])
        kinds = [d["kind"] for d in results["disagreements"]]
        self.assertEqual(sorted(kinds), ["LABEL_DIFFERS_FROM_RULE", "RUBRIC_FAILS_DETERMINISTIC_PASSES"])
        label_row = next(d for d in results["disagreements"] if d["kind"] == "LABEL_DIFFERS_FROM_RULE")
        self.assertEqual((label_row["labeler"], label_row["label_score"], label_row["rule_score"]), ("ann", 2, 1))
        self.assertEqual(results["agreement"]["pairs"][0]["items"], 1)
        self.assertEqual(validate_instance(results, load_schema("results")), [])


class InputMismatchTests(unittest.TestCase):
    def setUp(self):
        self.inputs = replay_inputs()
        evals = fixture_evaluations()
        self.findings = [f for e in evals.values() for f in e.findings]
        self.skips = [(e.record_id, s) for e in evals.values() for s in e.skipped]

    def test_findings_for_unknown_records_are_an_error(self):
        stray = make_finding("INV-999999", "schema", "SCHEMA_VALID", 2, "ok")
        with self.assertRaisesRegex(ResultsError, "INV-999999"):
            build_results(self.inputs, self.findings + [stray], self.skips)

    def test_records_without_findings_are_an_error(self):
        kept = [f for f in self.findings if f.record_id != "INV-100001"]
        with self.assertRaisesRegex(ResultsError, "INV-100001"):
            build_results(self.inputs, kept, self.skips)

    def test_labels_for_unknown_records_and_duplicate_labeler_names_are_errors(self):
        ghost = Labeler("ghost", "human")
        ghost.items[("INV-999999", "R1_VALUE_PLAUSIBILITY")] = make_finding(
            "INV-999999", "quality_rubric", "R1_VALUE_PLAUSIBILITY", 2, "x", evaluator="human")
        with self.assertRaisesRegex(ResultsError, "INV-999999"):
            build_results(self.inputs, self.findings, self.skips, labelers=[ghost])
        for names in (["a", "a"], ["rule"]):
            labs = [Labeler(n, "human") for n in names]
            with self.assertRaisesRegex(ResultsError, "unique"):
                build_results(self.inputs, self.findings, self.skips, labelers=labs)

    def test_duplicate_record_ids_are_an_error(self):
        with self.assertRaisesRegex(ResultsError, "duplicate"):
            build_results(self.inputs + [self.inputs[0]], self.findings, self.skips)

    def test_zero_records_produce_a_valid_empty_report(self):
        results = build_results([], [], [])
        self.assertEqual(validate_instance(results, load_schema("results")), [])
        report = render_report(results)
        self.assertIn("Records: **0**", report)
        self.assertIn("No findings below 2.", report)


class ReportRenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = fixture_results()
        cls.report = render_report(cls.results)

    def test_sections_follow_the_documented_layout(self):
        order = ["## Layer results", "## Field results", "## Quality rubric by criterion", "## Failure classes (what to fix first)",
                 "## Top tags", "## Disagreement view", "## Rubric agreement", "## Worst examples (with evidence)", "## Skipped checks"]
        positions = [self.report.index(h) for h in order]
        self.assertEqual(positions, sorted(positions))

    def test_layers_are_separate_rows_with_the_expected_counts(self):
        self.assertIn("| Schema | 14 (70.0%) | 2 (10.0%) | 4 (20.0%) | 0 (0.0%) |", self.report)
        self.assertIn("| Grounding | 16 (80.0%) | 0 (0.0%) | 3 (15.0%) | 1 (5.0%) |", self.report)
        self.assertIn("| Quality rubric | 15 (75.0%) | 0 (0.0%) | 4 (20.0%) | 1 (5.0%) |", self.report)
        self.assertNotIn("overall", self.report.lower())

    def test_simulated_banner_and_unmeasured_agreement_are_stated_honestly(self):
        self.assertIn("rule-based simulator with injected faults, not a real LLM", self.report)
        self.assertNotIn("simulator", render_report(fixture_results(run=None)))
        self.assertIn("Run provenance: not supplied", render_report(fixture_results(run=None)))
        self.assertIn("Not measured: no human or LLM labels were imported", self.report)
        self.assertIn("No labels imported", self.report)

    def test_every_failing_record_shows_its_evidence_text(self):
        for ex in self.results["worst_examples"]:
            self.assertIn(f"### {ex['record_id']}", self.report)
        self.assertIn("total 969.34 differs from subtotal 881.84 + tax_amount 0.00 = 881.84.", self.report)
        self.assertIn("more findings below 2 for this record", self.report)  # the truncated record is capped
        self.assertNotIn("more findings", render_report(self.results, max_evidence=50))

    def labeler_agreeing_on(self, n=None):
        scores = {(f["record_id"], f["criterion"]): f["score"] for r in self.results["records"] for f in r["findings"]
                  if f["layer"] == "quality_rubric"}
        ann = Labeler("ann", "human")  # SYNTHETIC labels that copy the rule score
        for (rid, crit), score in list(scores.items())[:n]:
            ann.items[(rid, crit)] = make_finding(rid, "quality_rubric", crit, score, "agree", evaluator="human")
        return ann

    def test_agreement_section_with_enough_labels_shows_exact_agreement_and_kappa_without_a_caveat(self):
        report = render_report(fixture_results(labelers=[self.labeler_agreeing_on()]))
        self.assertIn("| rule vs ann | 76 | 100.0% | 1.000 | 1.000 |", report)
        self.assertIn("None. Every imported label equals the rule score", report)
        self.assertNotIn("indicative only", report)
        self.assertNotIn("Not measured", report)
        self.assertNotIn("\n\n\n", report)

    def test_small_samples_and_undefined_kappa_carry_caveats_in_the_report(self):
        report = render_report(fixture_results(labelers=[self.labeler_agreeing_on(5)]))
        self.assertIn("only 5 shared items", report)
        self.assertIn("indicative only", report)
        self.assertIn("undefined", report)  # all five rule scores are 2: kappa cannot be computed

    def test_table_cells_escape_pipes(self):
        results = copy.deepcopy(self.results)
        results["failure_classes"][0]["example"]["evidence"] = "a | b"
        self.assertIn("a \\| b", render_report(results))


if __name__ == "__main__":
    unittest.main()
