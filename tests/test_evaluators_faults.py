"""Each of the 9 injected faults must be caught by the layer meant to catch it;
clean records must pass every layer. The expectations below are written from what
each fault means, then checked against the evaluators."""
import unittest
from collections import defaultdict

from evalhelpers import answer_key, fixture_evaluations
from extracteval.runner.providers import FAULT_KINDS

# fault -> findings that MUST exist: (layer, criterion, field, max_score, required_tags)
MUST_FLAG = {
    "hallucinated_vendor": [
        ("grounding", "VALUE_IN_SOURCE", "vendor_name", 0, {"UNSUPPORTED_INFERENCE"}),
        ("field_match", "FIELD_VALUE_MATCH", "vendor_name", 0, {"HALLUCINATED_VALUE"}),
    ],
    "wrong_total_amount": [
        ("field_match", "FIELD_VALUE_MATCH", "total", 0, {"INCONSISTENT_RECORD"}),
        ("quality_rubric", "R3_DOMAIN_CONSISTENCY", "total", 0, {"INCONSISTENT_TOTALS"}),
        ("grounding", "VALUE_IN_SOURCE", "total", 0, {"UNSUPPORTED_INFERENCE"}),
    ],
    "date_format_swap": [
        ("schema", "SCHEMA_VALID", "invoice_date", 0, {"FORMAT_ERROR"}),
        ("schema", "SCHEMA_VALID", "due_date", 0, {"FORMAT_ERROR"}),
        ("field_match", "FIELD_VALUE_MATCH", "invoice_date", 1, {"FORMAT_ERROR"}),
        ("field_match", "FIELD_VALUE_MATCH", "due_date", 1, {"FORMAT_ERROR"}),
        ("quality_rubric", "R4_AMBIGUITY_HANDLING", None, 1, {"NON_STANDARD_FORMAT"}),
    ],
    "missing_field": [
        ("schema", "SCHEMA_VALID", "tax_amount", 0, {"MISSING_FIELD"}),
        ("field_match", "FIELD_VALUE_MATCH", "tax_amount", 0, {"MISSING_FIELD"}),
        ("quality_rubric", "R2_STRUCTURAL_COMPLETENESS", "tax_amount", 0, {"INCOMPLETE_STRUCTURE"}),
    ],
    "implausible_due_date": [
        ("quality_rubric", "R1_VALUE_PLAUSIBILITY", "due_date", 0, {"UNREALISTIC_DATE_RANGE"}),
        ("grounding", "VALUE_IN_SOURCE", "due_date", 0, {"UNSUPPORTED_INFERENCE"}),
        ("field_match", "FIELD_VALUE_MATCH", "due_date", 0, {"HALLUCINATED_VALUE"}),
    ],
    "total_as_string": [
        ("schema", "SCHEMA_VALID", "total", 0, {"WRONG_TYPE"}),
        ("field_match", "FIELD_VALUE_MATCH", "total", 1, {"WRONG_TYPE"}),
    ],
    "markdown_fenced": [("schema", "RESPONSE_PARSEABLE", None, 1, {"NON_STANDARD_FORMAT"})],
    "prose_wrapped": [("schema", "RESPONSE_PARSEABLE", None, 1, {"NON_STANDARD_FORMAT"})],
    "truncated_json": [("schema", "RESPONSE_PARSEABLE", None, 0, {"FORMAT_ERROR"})],
}

# fault -> layers that must have NO finding below 2 (the fault is not their job)
MUST_BE_CLEAN = {
    "hallucinated_vendor": {"schema", "quality_rubric"},
    "wrong_total_amount": {"schema"},
    "date_format_swap": {"grounding"},
    "missing_field": {"grounding"},
    "implausible_due_date": {"schema"},
    "total_as_string": {"grounding", "quality_rubric"},
    "markdown_fenced": {"grounding", "field_match", "quality_rubric"},
    "prose_wrapped": {"grounding", "field_match", "quality_rubric"},
    "truncated_json": set(),
}


def flagged(evaluation, layer, criterion, field):
    return [f for f in evaluation.findings
            if f.layer == layer and f.criterion == criterion and (field is None or f.field == field)]


class FaultDetectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evals = fixture_evaluations()
        cls.key = answer_key()
        cls.by_fault = defaultdict(list)
        for rid, fault in cls.key.items():
            cls.by_fault[fault].append(rid)

    def test_matrix_covers_every_fault_kind_and_every_fault_is_in_the_fixtures(self):
        self.assertEqual(set(MUST_FLAG), set(FAULT_KINDS))
        self.assertEqual(set(MUST_BE_CLEAN), set(FAULT_KINDS))
        self.assertEqual(len(FAULT_KINDS), 9)
        for fault in FAULT_KINDS:
            self.assertEqual(len(self.by_fault[fault]), 1, fault)

    def test_each_fault_is_caught_by_the_intended_layer(self):
        for fault, expectations in MUST_FLAG.items():
            ev = self.evals[self.by_fault[fault][0]]
            for layer, criterion, field, max_score, tags in expectations:
                with self.subTest(fault=fault, layer=layer, criterion=criterion, field=field):
                    hits = [f for f in flagged(ev, layer, criterion, field) if f.score <= max_score]
                    self.assertTrue(hits, f"{fault}: no {layer}/{criterion}/{field} finding with score <= {max_score}")
                    self.assertTrue(any(tags <= set(f.tags) for f in hits), f"{fault}: tags {tags} not found in {[f.tags for f in hits]}")
                    self.assertTrue(all(f.evidence.strip() for f in hits))

    def test_layers_that_should_not_see_the_fault_stay_clean(self):
        for fault, layers in MUST_BE_CLEAN.items():
            ev = self.evals[self.by_fault[fault][0]]
            for layer in layers:
                with self.subTest(fault=fault, layer=layer):
                    bad = [f for f in ev.findings if f.layer == layer and f.score < 2]
                    self.assertEqual(bad, [], f"{fault}: unexpected {layer} findings {[f.evidence for f in bad]}")

    def test_date_swap_is_only_a_rubric_problem_for_ambiguity(self):
        ev = self.evals[self.by_fault["date_format_swap"][0]]
        rubric_low = {f.criterion for f in ev.findings if f.layer == "quality_rubric" and f.score < 2}
        self.assertEqual(rubric_low, {"R4_AMBIGUITY_HANDLING"})

    def test_truncated_output_fails_every_field_and_skips_dependent_layers(self):
        ev = self.evals[self.by_fault["truncated_json"][0]]
        fm = [f for f in ev.findings if f.layer == "field_match"]
        self.assertEqual(len(fm), 8)
        self.assertTrue(all(f.score == 0 for f in fm))
        self.assertEqual([f for f in ev.findings if f.layer in ("grounding", "quality_rubric")], [])
        skipped = {s.layer for s in ev.skipped}
        self.assertTrue({"grounding", "quality_rubric"} <= skipped)

    def test_clean_records_pass_every_layer_with_no_tags(self):
        clean = self.by_fault["none"]
        self.assertEqual(len(clean), 11)
        for rid in clean:
            ev = self.evals[rid]
            with self.subTest(record=rid):
                self.assertEqual([f for f in ev.findings if f.score < 2], [])
                self.assertTrue(all(not f.tags for f in ev.findings))
                counts = {layer: sum(f.layer == layer for f in ev.findings)
                          for layer in ("schema", "grounding", "field_match", "quality_rubric")}
                self.assertEqual(counts, {"schema": 2, "grounding": 8, "field_match": 8, "quality_rubric": 4})
                self.assertEqual(ev.skipped, [])

    def test_only_faulted_records_have_findings_below_2(self):
        for rid, fault in self.key.items():
            low = [f for f in self.evals[rid].findings if f.score < 2]
            self.assertEqual(bool(low), fault != "none", f"{rid} ({fault})")

    def test_rubric_alone_misses_text_level_faults_that_other_layers_catch(self):
        # D8 'disagreement' rationale in reverse: the hallucinated vendor passes the rubric.
        ev = self.evals[self.by_fault["hallucinated_vendor"][0]]
        self.assertTrue(all(f.score == 2 for f in ev.findings if f.layer == "quality_rubric"))


if __name__ == "__main__":
    unittest.main()
