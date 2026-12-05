"""Failure analysis on hand-built findings and on the simulated fixtures."""
import unittest
from collections import defaultdict

from evalhelpers import answer_key, fixture_evaluations
from extracteval.analysis import stats
from extracteval.contracts import load_taxonomy
from extracteval.evaluators import make_finding
from extracteval.runner.providers import FAULT_KINDS


def F(rid, layer, score, criterion="X", tags=(), field=None, evidence="e"):
    if layer == "quality_rubric":
        criterion = criterion if criterion.startswith("R") else "R1_VALUE_PLAUSIBILITY"
    return make_finding(rid, layer, criterion, score, evidence, tags, field)


class VerdictTests(unittest.TestCase):
    def test_verdict_rules(self):
        self.assertEqual(stats.verdict_of([]), "not_evaluated")
        self.assertEqual(stats.verdict_of([2, 2]), "pass")
        self.assertEqual(stats.verdict_of([2, 1]), "partial")
        self.assertEqual(stats.verdict_of([1, 0, 2]), "fail")

    def test_layer_results_count_not_evaluated_separately_and_use_all_records_as_denominator(self):
        findings = [F("A", "schema", 2), F("B", "schema", 1), F("C", "schema", 0),
                    F("A", "grounding", 2)]  # B and C have no grounding findings
        verdicts = stats.layer_verdicts(findings, ["A", "B", "C", "D"])
        rows = {r["layer"]: r for r in stats.layer_results(verdicts)}
        self.assertEqual({k: rows["schema"][k] for k in ("records", "pass", "partial", "fail", "not_evaluated")},
                         {"records": 4, "pass": 1, "partial": 1, "fail": 1, "not_evaluated": 1})
        self.assertEqual((rows["grounding"]["pass"], rows["grounding"]["not_evaluated"]), (1, 3))
        for row in rows.values():
            self.assertEqual(row["pass"] + row["partial"] + row["fail"] + row["not_evaluated"], 4)

    def test_there_is_no_combined_layer_or_score(self):
        rows = stats.layer_results(stats.layer_verdicts([F("A", "schema", 2)], ["A"]))
        self.assertEqual([r["layer"] for r in rows], ["schema", "grounding", "field_match", "quality_rubric"])


class FieldAndCriterionTests(unittest.TestCase):
    def test_field_results_take_the_lowest_score_per_record_and_count_missing_as_not_evaluated(self):
        findings = [F("A", "field_match", 2, field="total"), F("B", "field_match", 1, field="total"),
                    F("C", "field_match", 0, field="total"), F("C", "field_match", 2, field="total"),
                    F("A", "grounding", 0, field="total")]
        rows = {(r["layer"], r["field"]): r for r in stats.field_results(findings, ["A", "B", "C", "D"])}
        fm = rows[("field_match", "total")]
        self.assertEqual((fm["score_2"], fm["score_1"], fm["score_0"], fm["not_evaluated"]), (1, 1, 1, 1))
        self.assertEqual(rows[("grounding", "total")]["score_0"], 1)
        self.assertEqual(rows[("field_match", "vendor_name")]["not_evaluated"], 4)

    def test_rubric_distribution_covers_every_taxonomy_criterion(self):
        findings = [F("A", "quality_rubric", 2, "R1_VALUE_PLAUSIBILITY"), F("B", "quality_rubric", 0, "R1_VALUE_PLAUSIBILITY"),
                    F("A", "quality_rubric", 1, "R3_DOMAIN_CONSISTENCY")]
        rows = {r["criterion"]: r for r in stats.rubric_distribution(findings, ["A", "B", "C"])}
        self.assertEqual(set(rows), set(load_taxonomy()["rubric_criteria"]))
        r1 = rows["R1_VALUE_PLAUSIBILITY"]
        self.assertEqual((r1["score_2"], r1["score_1"], r1["score_0"], r1["not_evaluated"]), (1, 0, 1, 1))
        self.assertEqual(rows["R3_DOMAIN_CONSISTENCY"]["score_1"], 1)
        self.assertEqual(rows["R2_STRUCTURAL_COMPLETENESS"]["not_evaluated"], 3)


class FailureClassTests(unittest.TestCase):
    def test_tag_to_class_mapping(self):
        self.assertEqual(stats.failure_classes_of(["UNSUPPORTED_INFERENCE"]), {"HALLUCINATED_VALUE"})
        self.assertEqual(stats.failure_classes_of(["WRONG_TYPE"]), {"WRONG_TYPE"})
        self.assertEqual(stats.failure_classes_of(["IMPLAUSIBLE_VALUE"]), {"IMPLAUSIBLE_VALUE"})
        self.assertEqual(stats.failure_classes_of(["INCONSISTENT_TOTALS", "DOMAIN_RULE_VIOLATION"]), {"INCONSISTENT_RECORD"})
        self.assertEqual(stats.failure_classes_of(["FORMAT_ERROR", "AMBIGUITY_UNRESOLVED"]), {"FORMAT_ERROR", "AMBIGUITY_MISHANDLED"})
        self.assertEqual(stats.failure_classes_of([]), {stats.UNCLASSIFIED})
        with self.assertRaises(ValueError):
            stats.failure_classes_of(["NOT_A_TAG"])

    def test_every_taxonomy_tag_maps_to_a_class(self):
        tax = load_taxonomy()
        for tag in list(tax["review_tags"]) + list(tax["failure_classes"]):
            self.assertTrue(stats.failure_classes_of([tag]) <= set(tax["failure_classes"]))

    def test_counts_are_per_class_ranked_and_a_finding_counts_once_per_class(self):
        findings = [
            F("A", "quality_rubric", 0, "R3_DOMAIN_CONSISTENCY", ["INCONSISTENT_TOTALS", "DOMAIN_RULE_VIOLATION"]),  # one class, once
            F("A", "field_match", 0, tags=["INCONSISTENT_RECORD"]),
            F("B", "grounding", 0, tags=["UNSUPPORTED_INFERENCE"]),
            F("C", "grounding", 0, tags=["UNSUPPORTED_INFERENCE"]),
            F("C", "field_match", 1),                       # below 2 with no tag
            F("D", "schema", 2),                            # passing: ignored
        ]
        rows = {r["failure_class"]: r for r in stats.failure_class_counts(findings)}
        self.assertEqual((rows["INCONSISTENT_RECORD"]["records"], rows["INCONSISTENT_RECORD"]["findings"]), (1, 2))
        self.assertEqual((rows["HALLUCINATED_VALUE"]["records"], rows["HALLUCINATED_VALUE"]["findings"]), (2, 2))
        self.assertEqual(rows[stats.UNCLASSIFIED]["findings"], 1)
        self.assertNotIn("FORMAT_ERROR", rows)
        order = [r["failure_class"] for r in stats.failure_class_counts(findings)]
        self.assertEqual(order[0], "HALLUCINATED_VALUE")  # most records first
        layers = {l["layer"]: l["findings"] for l in rows["INCONSISTENT_RECORD"]["layers"]}
        self.assertEqual(layers, {"field_match": 1, "quality_rubric": 1})

    def test_example_is_the_lowest_score_then_first_record(self):
        findings = [F("B", "grounding", 0, tags=["UNSUPPORTED_INFERENCE"], evidence="later"),
                    F("A", "field_match", 1, tags=["HALLUCINATED_VALUE"], evidence="partial"),
                    F("A", "grounding", 0, tags=["UNSUPPORTED_INFERENCE"], evidence="first", field="vendor_name")]
        ex = stats.failure_class_counts(findings)[0]["example"]
        self.assertEqual((ex["record_id"], ex["evidence"], ex["field"]), ("A", "first", "vendor_name"))

    def test_tag_counts(self):
        findings = [F("A", "schema", 0, tags=["FORMAT_ERROR"]), F("A", "schema", 0, tags=["FORMAT_ERROR"]),
                    F("B", "schema", 1, tags=["NON_STANDARD_FORMAT"])]
        rows = {r["tag"]: r for r in stats.tag_counts(findings)}
        self.assertEqual((rows["FORMAT_ERROR"]["records"], rows["FORMAT_ERROR"]["findings"]), (1, 2))
        self.assertEqual(rows["NON_STANDARD_FORMAT"]["failure_class"], "FORMAT_ERROR")


class DisagreementAndExampleTests(unittest.TestCase):
    def test_rubric_failure_with_all_deterministic_layers_passing_is_a_disagreement(self):
        findings = [F("A", "schema", 2), F("A", "grounding", 2), F("A", "field_match", 2),
                    F("A", "quality_rubric", 1, "R1_VALUE_PLAUSIBILITY", ["IMPLAUSIBLE_VALUE"], evidence="odd tax rate"),
                    F("A", "quality_rubric", 2, "R2_STRUCTURAL_COMPLETENESS")]
        v = stats.layer_verdicts(findings, ["A"])
        out = stats.rubric_vs_deterministic(findings, v)
        self.assertEqual(out, [{"record_id": "A", "kind": "RUBRIC_FAILS_DETERMINISTIC_PASSES",
                                "criterion": "R1_VALUE_PLAUSIBILITY", "rule_score": 1, "rule_evidence": "odd tax rate"}])

    def test_partial_failed_or_unevaluated_deterministic_layers_are_not_disagreements(self):
        for deterministic in ({"schema": 1}, {"grounding": 0}, {"field_match": 0}, {"schema": None}):
            with self.subTest(deterministic=deterministic):
                scores = {"schema": 2, "grounding": 2, "field_match": 2, **deterministic}
                findings = [F("A", layer, s) for layer, s in scores.items() if s is not None]
                findings.append(F("A", "quality_rubric", 0, "R3_DOMAIN_CONSISTENCY", ["INCONSISTENT_TOTALS"]))
                self.assertEqual(stats.rubric_vs_deterministic(findings, stats.layer_verdicts(findings, ["A"])), [])

    def test_worst_examples_order_and_limit(self):
        findings = (
            [F("many", "field_match", 0, field=f"f{i}") for i in range(5)] + [F("many", "schema", 0)] +
            [F("two_layers", "schema", 0), F("two_layers", "grounding", 0), F("two_layers", "field_match", 1)] +
            [F("a_one", "schema", 0), F("a_one", "grounding", 0)] +
            [F("partial_only", "schema", 1)] + [F("clean", "schema", 2)]
        )
        v = stats.layer_verdicts(findings, ["many", "two_layers", "a_one", "partial_only", "clean"])
        rows = stats.worst_examples(findings, v, top=10)
        self.assertEqual([r["record_id"] for r in rows], ["many", "two_layers", "a_one", "partial_only"])
        self.assertEqual(rows[0]["failing_layers"], ["schema", "field_match"])
        self.assertEqual(rows[3]["failing_layers"], [])
        self.assertEqual(len(stats.worst_examples(findings, v, top=2)), 2)


# fault -> failure classes that its record must be assigned (written from what each fault means)
EXPECTED_CLASSES = {
    "hallucinated_vendor": {"HALLUCINATED_VALUE"},
    "wrong_total_amount": {"INCONSISTENT_RECORD", "HALLUCINATED_VALUE"},
    "date_format_swap": {"FORMAT_ERROR", "AMBIGUITY_MISHANDLED"},
    "missing_field": {"MISSING_FIELD", "PARTIAL_EXTRACTION"},
    "implausible_due_date": {"IMPLAUSIBLE_VALUE"},
    "total_as_string": {"WRONG_TYPE"},
    "markdown_fenced": {"FORMAT_ERROR"},
    "prose_wrapped": {"FORMAT_ERROR"},
    "truncated_json": {"FORMAT_ERROR"},
}


class SimulatedFixtureAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evals = fixture_evaluations()
        cls.key = answer_key()
        cls.ids = list(cls.evals)
        cls.findings = [f for e in cls.evals.values() for f in e.findings]
        cls.verdicts = stats.layer_verdicts(cls.findings, cls.ids)

    def test_layer_results_match_what_the_injected_faults_imply(self):
        rows = {r["layer"]: r for r in stats.layer_results(self.verdicts)}
        expect = {  # (pass, partial, fail, not_evaluated)
            "schema": (14, 2, 4, 0),          # fail: truncated, total_as_string, date swap, missing; partial: fence, prose
            "grounding": (16, 0, 3, 1),       # fail: vendor, total, due date; not evaluated: truncated
            "field_match": (13, 1, 6, 0),     # partial: total_as_string
            "quality_rubric": (15, 0, 4, 1),  # fail: total, date ambiguity, missing field, due date
        }
        for layer, (p, pa, f, ne) in expect.items():
            with self.subTest(layer=layer):
                self.assertEqual((rows[layer]["pass"], rows[layer]["partial"], rows[layer]["fail"], rows[layer]["not_evaluated"]), (p, pa, f, ne))

    def test_every_fault_lands_in_the_expected_failure_classes(self):
        self.assertEqual(set(EXPECTED_CLASSES), set(FAULT_KINDS))
        by_fault = {fault: rid for rid, fault in self.key.items() if fault != "none"}
        for fault, classes in EXPECTED_CLASSES.items():
            with self.subTest(fault=fault):
                own = [f for f in self.evals[by_fault[fault]].findings]
                got = {r["failure_class"] for r in stats.failure_class_counts(own)}
                self.assertTrue(classes <= got, f"{fault}: expected {classes} within {got}")
                self.assertNotIn(stats.UNCLASSIFIED, got, f"{fault}: a finding below 2 has no tag")

    def test_clean_records_contribute_nothing_to_failure_analysis(self):
        clean = [f for f in self.findings if self.key[f.record_id] == "none"]
        self.assertEqual(stats.failure_class_counts(clean), [])
        self.assertEqual(stats.tag_counts(clean), [])

    def test_no_simulated_fault_is_a_rubric_only_disagreement(self):
        # Every rubric-flagged simulated record also fails or partially fails a deterministic layer.
        self.assertEqual(stats.rubric_vs_deterministic(self.findings, self.verdicts), [])

    def test_unparseable_record_ranks_first_in_worst_examples(self):
        worst = stats.worst_examples(self.findings, self.verdicts, 3)
        truncated = next(rid for rid, f in self.key.items() if f == "truncated_json")
        self.assertEqual(worst[0]["record_id"], truncated)


if __name__ == "__main__":
    unittest.main()
