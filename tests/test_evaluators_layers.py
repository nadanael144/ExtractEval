"""Unit tests for the schema, grounding and field-match layers, plus cross-layer contract rules."""
import unittest
from decimal import Decimal

from evalhelpers import DROP, GOOD, GOOD_SOURCE, fixture_evaluations, make_input, with_fields
from extracteval import reasons as R
from extracteval.contracts import load_schema, load_taxonomy
from extracteval.evaluators import (
    EvalInput, FindingError, allowed_tags, evaluate_field_match, evaluate_grounding, evaluate_record,
    evaluate_schema, make_finding,
)
from extracteval.evaluators.schema_eval import CODE_TO_FAILURE_CLASS
from extracteval.schema import validate_instance


def by_field(output):
    return {f.field: f for f in output.findings if f.field}


class FindingContractTests(unittest.TestCase):
    def test_every_emitted_finding_conforms_to_the_finding_contract_and_taxonomy(self):
        schema, tax = load_schema("finding"), load_taxonomy()
        evals = fixture_evaluations()
        self.assertGreater(sum(len(e.findings) for e in evals.values()), 400)
        for ev in evals.values():
            for f in ev.findings:
                d = f.to_dict()
                with self.subTest(record=f.record_id, layer=f.layer, criterion=f.criterion, field=f.field):
                    self.assertEqual(validate_instance(d, schema), [])
                    self.assertTrue(f.evidence.strip())
                    self.assertTrue(set(f.tags) <= allowed_tags(f.layer))
                    if f.layer == "quality_rubric":
                        self.assertIn(f.criterion, tax["rubric_criteria"])
                        self.assertTrue(set(f.tags) <= set(tax["review_tags"]))
                    self.assertEqual(f.evaluator, "rule")

    def test_every_tag_used_maps_to_an_existing_failure_class(self):
        tax = load_taxonomy()
        classes = set(tax["failure_classes"])
        for ev in fixture_evaluations().values():
            for f in ev.findings:
                for tag in f.tags:
                    self.assertTrue(tag in classes or tax["review_tags"][tag] in classes, tag)

    def test_make_finding_rejects_contract_violations(self):
        with self.assertRaises(FindingError):
            make_finding("INV-1", "schema", "X", 3, "bad score")
        with self.assertRaises(FindingError):
            make_finding("INV-1", "schema", "X", 1, "")
        with self.assertRaises(FindingError):
            make_finding("INV-1", "schema", "X", 1, "ok", ["NOT_A_TAG"])
        with self.assertRaises(FindingError):
            make_finding("INV-1", "quality_rubric", "R9_MADE_UP", 1, "ok")
        with self.assertRaises(FindingError):  # failure classes are not review tags on rubric findings
            make_finding("INV-1", "quality_rubric", "R2_STRUCTURAL_COMPLETENESS", 0, "ok", ["MISSING_FIELD"])

    def test_output_is_deterministic(self):
        a = [f.to_dict() for e in fixture_evaluations().values() for f in e.findings]
        b = [f.to_dict() for e in fixture_evaluations().values() for f in e.findings]
        self.assertEqual(a, b)

    def test_layers_other_than_field_match_never_read_gold(self):
        with_gold = make_input(with_fields(total=999.0), gold=dict(GOOD))
        without = make_input(with_fields(total=999.0), gold=None)
        a, b = evaluate_record(with_gold), evaluate_record(without)
        strip = lambda ev: [f.to_dict() for f in ev.findings if f.layer != "field_match"]
        self.assertEqual(strip(a), strip(b))
        self.assertEqual([f for f in b.findings if f.layer == "field_match"], [])
        self.assertTrue(any(s.layer == "field_match" for s in b.skipped))


class SchemaLayerTests(unittest.TestCase):
    def test_valid_bare_json_scores_two_on_both_criteria(self):
        out = evaluate_schema(make_input(dict(GOOD)))
        self.assertEqual({(f.criterion, f.score) for f in out.findings},
                         {("RESPONSE_PARSEABLE", 2), ("SCHEMA_VALID", 2)})

    def test_every_validator_code_maps_to_a_failure_class(self):
        classes = set(load_taxonomy()["failure_classes"])
        emitted = {R.MISSING_FIELD, R.WRONG_TYPE, R.INVALID_FORMAT, R.OUT_OF_RANGE, R.ENUM_VIOLATION, R.UNKNOWN_FIELD}
        self.assertTrue(emitted <= set(CODE_TO_FAILURE_CLASS))
        self.assertTrue(set(CODE_TO_FAILURE_CLASS.values()) <= classes)

    def test_each_violation_kind_becomes_its_own_finding_with_field_and_tag(self):
        cases = {
            "missing": (with_fields(currency=DROP), "currency", "MISSING_FIELD"),
            "wrong_type": (with_fields(subtotal="100"), "subtotal", "WRONG_TYPE"),
            "bad_format": (with_fields(invoice_id="INV-12"), "invoice_id", "FORMAT_ERROR"),
            "bad_date": (with_fields(invoice_date="2026-13-45"), "invoice_date", "FORMAT_ERROR"),
            "enum": (with_fields(currency="XYZ"), "currency", "FORMAT_ERROR"),
            "range": (with_fields(total=-5.0), "total", "IMPLAUSIBLE_VALUE"),
            "unknown": ({**GOOD, "notes": "hi"}, "notes", "HALLUCINATED_VALUE"),
        }
        for name, (record, field, tag) in cases.items():
            with self.subTest(case=name):
                findings = [f for f in evaluate_schema(make_input(record)).findings if f.criterion == "SCHEMA_VALID"]
                self.assertTrue(any(f.field == field and f.score == 0 and tag in f.tags for f in findings), name)

    def test_multiple_violations_give_multiple_findings(self):
        findings = [f for f in evaluate_schema(make_input(with_fields(currency="XYZ", subtotal="1", vendor_name=DROP))).findings
                    if f.criterion == "SCHEMA_VALID"]
        self.assertEqual({f.field for f in findings}, {"currency", "subtotal", "vendor_name"})

    def test_business_rules_are_not_a_schema_concern(self):
        out = evaluate_schema(make_input(with_fields(total=999.0, due_date="2026-01-01")))
        self.assertTrue(all(f.score == 2 for f in out.findings))

    def test_provider_error_unparseable_and_quirks(self):
        err = evaluate_schema(EvalInput("INV-1", response_error="HTTP 500"))
        self.assertEqual((err.findings[0].score, err.findings[0].tags), (0, ("MISSING_FIELD",)))
        self.assertIn("HTTP 500", err.findings[0].evidence)
        bad = evaluate_schema(EvalInput("INV-1", parse_error="invalid JSON: x"))
        self.assertEqual((bad.findings[0].score, bad.findings[0].tags), (0, ("FORMAT_ERROR",)))
        self.assertEqual(len(bad.skipped), 1)
        quirk = evaluate_schema(make_input(dict(GOOD), format_quirks=["markdown_fence", "surrounding_prose"]))
        parse = [f for f in quirk.findings if f.criterion == "RESPONSE_PARSEABLE"][0]
        self.assertEqual((parse.score, parse.tags), (1, ("NON_STANDARD_FORMAT",)))
        self.assertIn("markdown_fence", parse.evidence)


class GroundingLayerTests(unittest.TestCase):
    def grade(self, parsed, source=GOOD_SOURCE, **kw):
        return by_field(evaluate_grounding(make_input(parsed, source=source), **kw))

    def test_clean_record_is_fully_grounded(self):
        got = self.grade(dict(GOOD))
        self.assertEqual(set(got), set(GOOD))
        self.assertTrue(all(f.score == 2 and not f.tags for f in got.values()))

    def test_prose_layout_dates_ground_after_normalisation(self):
        source = ("From: Nile Supplies Co\nRef INV-100001 issued on 1 Mar 2026, payment due by 31 Mar 2026.\n"
                  "Amounts in USD -- net 100.00, VAT 14.00, grand total 114.00.")
        got = self.grade(dict(GOOD), source=source)
        self.assertTrue(all(f.score == 2 for f in got.values()))
        self.assertIn("normalisation", got["invoice_date"].evidence)

    def test_ungrounded_values_are_flagged_per_field(self):
        cases = [
            ("vendor_name", "Nile Supplies Co International Ltd"), ("invoice_id", "INV-999999"),
            ("currency", "EUR"), ("invoice_date", "2026-04-01"), ("subtotal", 101.0), ("total", 120.5),
        ]
        for field, value in cases:
            with self.subTest(field=field):
                f = self.grade(with_fields(**{field: value}))[field]
                self.assertEqual((f.score, f.tags), (0, ("UNSUPPORTED_INFERENCE",)))
                self.assertIn("does not appear", f.evidence)

    def test_vendor_evidence_names_the_closest_span(self):
        f = self.grade(with_fields(vendor_name="Nile Supplies Co International Ltd"))["vendor_name"]
        self.assertIn("Nile Supplies Co", f.evidence)

    def test_lossy_text_normalisation_scores_one(self):
        f = self.grade(with_fields(vendor_name="NILE  supplies co."))["vendor_name"]
        self.assertEqual((f.score, f.tags), (1, ()))
        self.assertIn("normalisation", f.evidence)

    def test_amounts_with_thousands_separators_and_numeric_text_ground(self):
        source = "Vendor: Nile Supplies Co\nTotal Due: 1,234.50"
        f = self.grade(with_fields(total=1234.5), source=source)["total"]
        self.assertEqual(f.score, 2)
        g = self.grade(with_fields(total="1,234.50"), source=source)["total"]  # type error is the schema layer's job
        self.assertEqual(g.score, 2)

    def test_id_digits_do_not_ground_an_amount(self):
        # 100001 appears only inside INV-100001, and money must be two-decimal text.
        f = self.grade(with_fields(subtotal=100001.0))["subtotal"]
        self.assertEqual(f.score, 0)

    def test_unusable_values_are_skipped_not_scored(self):
        out = evaluate_grounding(make_input(with_fields(vendor_name=123, total="abc", tax_amount=DROP)))
        fields = {f.field for f in out.findings}
        self.assertFalse(fields & {"vendor_name", "total", "tax_amount"})
        self.assertEqual({s.scope for s in out.skipped}, {"vendor_name", "total", "tax_amount"})

    def test_no_source_or_no_parse_skips_the_layer(self):
        self.assertEqual(evaluate_grounding(make_input(dict(GOOD), source=None)).findings, [])
        self.assertEqual(evaluate_grounding(make_input(None)).findings, [])

    def test_derived_fields_are_checked_by_rule_not_by_source_span(self):
        source = GOOD_SOURCE.replace("Total Due: 114.00", "")
        plain = self.grade(dict(GOOD), source=source)["total"]
        self.assertEqual(plain.score, 0)  # not derived: absent from source, flagged
        derived = self.grade(dict(GOOD), source=source, derived_fields=frozenset({"total"}))["total"]
        self.assertEqual((derived.score, derived.tags), (2, ()))
        self.assertIn("derived", derived.evidence)
        wrong = self.grade(with_fields(total=120.0), source=source, derived_fields=frozenset({"total"}))["total"]
        self.assertEqual(wrong.score, 0)
        self.assertIn("checked by rule", wrong.evidence)

    def test_unknown_derived_field_rule_is_a_loud_error(self):
        with self.assertRaises(ValueError):
            evaluate_grounding(make_input(dict(GOOD)), derived_fields=frozenset({"vendor_name"}))


class FieldMatchLayerTests(unittest.TestCase):
    def grade(self, **changes):
        parsed = with_fields(**changes)
        return by_field(evaluate_field_match(make_input(parsed, gold=dict(GOOD))))

    def test_exact_record_matches_on_all_eight_fields(self):
        got = by_field(evaluate_field_match(make_input(dict(GOOD), gold=dict(GOOD))))
        self.assertEqual(len(got), 8)
        self.assertTrue(all(f.score == 2 and not f.tags for f in got.values()))

    def test_numeric_tolerance(self):
        self.assertEqual(self.grade(total=114.0)["total"].score, 2)
        within = self.grade(total=114.01)["total"]
        self.assertEqual((within.score, within.tags), (1, ()))
        self.assertIn("tolerance", within.evidence)
        self.assertEqual(self.grade(total=114.02)["total"].score, 0)

    def test_float_noise_does_not_break_equality(self):
        gold = dict(GOOD, subtotal=0.1 + 0.2)  # 0.30000000000000004
        out = by_field(evaluate_field_match(make_input(with_fields(subtotal=0.3), gold=gold)))
        self.assertEqual(out["subtotal"].score, 2)  # money is compared in cents; float noise is not a mismatch
        out2 = by_field(evaluate_field_match(make_input(with_fields(subtotal=0.3), gold=dict(GOOD, subtotal=0.3))))
        self.assertEqual(out2["subtotal"].score, 2)

    def test_numeric_text_is_right_value_wrong_type(self):
        ok = self.grade(total="114.00")["total"]
        self.assertEqual((ok.score, ok.tags), (1, ("WRONG_TYPE",)))
        comma = by_field(evaluate_field_match(make_input(with_fields(total="1,234.50"), gold=dict(GOOD, total=1234.5))))["total"]
        self.assertEqual(comma.score, 1)
        wrong = self.grade(total="115.00")["total"]
        self.assertEqual((wrong.score, wrong.tags), (0, ("WRONG_TYPE",)))
        junk = self.grade(total="n/a")["total"]
        self.assertEqual((junk.score, junk.tags), (0, ("WRONG_TYPE",)))
        self.assertEqual(self.grade(total=True)["total"].score, 0)  # bool is not a number
        self.assertEqual(self.grade(total=None)["total"].score, 0)

    def test_numeric_mismatch_class_depends_on_internal_consistency(self):
        inconsistent = self.grade(total=201.5)["total"]
        self.assertEqual(inconsistent.tags, ("INCONSISTENT_RECORD",))
        consistent = self.grade(subtotal=200.0, total=214.0)["subtotal"]  # arithmetic holds, value is wrong
        self.assertEqual((consistent.score, consistent.tags), (0, ("HALLUCINATED_VALUE",)))

    def test_text_normalised_comparison(self):
        f = self.grade(vendor_name="  nile   SUPPLIES co ")["vendor_name"]
        self.assertEqual((f.score, f.tags), (1, ("FORMAT_ERROR",)))
        self.assertEqual(self.grade(currency="usd")["currency"].score, 1)
        wrong = self.grade(vendor_name="Delta Office Systems")["vendor_name"]
        self.assertEqual((wrong.score, wrong.tags), (0, ("HALLUCINATED_VALUE",)))
        self.assertEqual(self.grade(vendor_name=42)["vendor_name"].tags, ("WRONG_TYPE",))

    def test_date_normalisation_never_guesses(self):
        unambiguous = self.grade(invoice_date="01.03.2026", due_date="31/03/2026")
        self.assertEqual(unambiguous["due_date"].score, 1)           # only reading is 31 Mar
        self.assertEqual(unambiguous["invoice_date"].score, 0)       # 01.03 is 1 Mar or 3 Jan: ambiguous
        self.assertIn("AMBIGUITY_UNRESOLVED", unambiguous["invoice_date"].tags)
        self.assertIn("not credited", unambiguous["invoice_date"].evidence)
        long_form = self.grade(due_date="31 Mar 2026")["due_date"]
        self.assertEqual((long_form.score, long_form.tags), (1, ("FORMAT_ERROR",)))
        wrong = self.grade(due_date="2026-04-30")["due_date"]
        self.assertEqual((wrong.score, wrong.tags), (0, ("HALLUCINATED_VALUE",)))
        self.assertEqual(self.grade(due_date="soon")["due_date"].score, 0)
        self.assertEqual(self.grade(due_date=20260331)["due_date"].tags, ("WRONG_TYPE",))

    def test_missing_field_unparsed_and_provider_error(self):
        self.assertEqual(self.grade(tax_amount=DROP)["tax_amount"].tags, ("MISSING_FIELD",))
        unparsed = by_field(evaluate_field_match(EvalInput("INV-1", parse_error="invalid JSON", gold=dict(GOOD))))
        self.assertEqual(len(unparsed), 8)
        self.assertTrue(all(f.score == 0 and f.tags == ("FORMAT_ERROR",) for f in unparsed.values()))
        errored = by_field(evaluate_field_match(EvalInput("INV-1", response_error="timeout", gold=dict(GOOD))))
        self.assertTrue(all(f.tags == ("MISSING_FIELD",) for f in errored.values()))

    def test_without_gold_the_layer_is_skipped(self):
        out = evaluate_field_match(make_input(dict(GOOD), gold=None))
        self.assertEqual((out.findings, len(out.skipped)), ([], 1))


if __name__ == "__main__":
    unittest.main()
