"""Quality rubric: edge cases per criterion, config handling, and documentation."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from evalhelpers import DROP, GOOD, GOOD_SOURCE, ROOT, make_input, with_fields
from extracteval.contracts import load_schema, load_taxonomy
from extracteval.evaluators import (
    RubricConfigError, evaluate_rubric, load_rubric_config, parse_rubric_config,
)
from extracteval.evaluators.rubric_config import DEFAULT_CONFIG_PATH, REQUIRED_KEYS

R1, R2, R3, R4 = ("R1_VALUE_PLAUSIBILITY", "R2_STRUCTURAL_COMPLETENESS",
                  "R3_DOMAIN_CONSISTENCY", "R4_AMBIGUITY_HANDLING")


def rubric(parsed, source=GOOD_SOURCE, config=None):
    out = evaluate_rubric(make_input(parsed, source=source), config)
    return {f.criterion: f for f in out.findings}, out


def invoice_with_terms(days):
    from datetime import date, timedelta
    inv = date(2026, 3, 1)
    return with_fields(due_date=(inv + timedelta(days=days)).isoformat())


class RubricBasicsTests(unittest.TestCase):
    def test_clean_record_scores_two_on_all_four_criteria_with_evidence(self):
        got, out = rubric(dict(GOOD))
        self.assertEqual(set(got), {R1, R2, R3, R4})
        for f in got.values():
            self.assertEqual((f.score, f.tags, f.layer, f.evaluator), (2, (), "quality_rubric", "rule"))
            self.assertTrue(f.evidence.strip())
        self.assertEqual(out.skipped, [])

    def test_criteria_are_exactly_the_taxonomy_criteria(self):
        got, _ = rubric(dict(GOOD))
        self.assertEqual(set(got), set(load_taxonomy()["rubric_criteria"]))

    def test_unparsed_record_emits_nothing_and_reports_the_skip(self):
        out = evaluate_rubric(make_input(None))
        self.assertEqual(out.findings, [])
        self.assertEqual(len(out.skipped), 1)

    def test_finding_for_a_failure_names_the_problem_field_and_quotes_the_values(self):
        got, _ = rubric(with_fields(total=1450.0, subtotal=1200.0, tax_amount=168.0))
        f = got[R3]
        self.assertEqual((f.score, f.field, f.tags), (0, "total", ("INCONSISTENT_TOTALS",)))
        self.assertEqual(f.evidence, "total 1450.00 differs from subtotal 1200.00 + tax_amount 168.00 = 1368.00.")


class R1PlausibilityTests(unittest.TestCase):
    def test_payment_terms_boundaries(self):
        expected = {0: 1, 14: 1, 15: 2, 30: 2, 60: 2, 61: 1, 180: 1, 181: 0, 400: 0}
        for days, score in expected.items():
            with self.subTest(days=days):
                f = rubric(invoice_with_terms(days))[0][R1]
                self.assertEqual(f.score, score)
                if score < 2:
                    self.assertEqual((f.field, f.tags), ("due_date", ("UNREALISTIC_DATE_RANGE",)))
                    self.assertIn(f"{days} days", f.evidence)

    def test_negative_terms_belong_to_r3_not_r1(self):
        got, _ = rubric(with_fields(due_date="2026-02-20"))
        self.assertEqual(got[R3].score, 0)
        self.assertEqual(got[R3].tags, ("DOMAIN_RULE_VIOLATION",))
        self.assertEqual(got[R1].score, 2)  # not double-counted
        self.assertIn("see R3", got[R1].evidence)

    def test_tax_rate_set_membership(self):
        typical = {0.0: 0.0, 0.05: 5.0, 0.14: 14.0, 0.20: 20.0}
        for rate, tax in typical.items():
            with self.subTest(rate=rate):
                got, _ = rubric(with_fields(tax_amount=tax, total=100.0 + tax))
                self.assertEqual(got[R1].score, 2)
        unusual, _ = rubric(with_fields(tax_amount=10.0, total=110.0))
        self.assertEqual((unusual[R1].score, unusual[R1].tags), (1, ("IMPLAUSIBLE_VALUE",)))
        self.assertIn("10.00%", unusual[R1].evidence)
        absurd, _ = rubric(with_fields(tax_amount=45.0, total=145.0))
        self.assertEqual(absurd[R1].score, 0)
        self.assertEqual(absurd[R1].field, "tax_amount")

    def test_typical_rate_survives_cent_rounding(self):
        got, _ = rubric(with_fields(subtotal=33.33, tax_amount=6.67, total=40.0))  # 20% of 33.33 = 6.666 -> 6.67
        self.assertEqual(got[R1].score, 2)

    def test_zero_and_huge_subtotals(self):
        zero, _ = rubric(with_fields(subtotal=0.0, tax_amount=0.0, total=0.0))
        self.assertEqual(zero[R1].score, 1)
        self.assertIn("zero-value", zero[R1].evidence)
        tax_on_zero, _ = rubric(with_fields(subtotal=0.0, tax_amount=5.0, total=5.0))
        self.assertEqual(tax_on_zero[R1].score, 0)
        huge, _ = rubric(with_fields(subtotal=2000000.0, tax_amount=0.0, total=2000000.0))
        self.assertEqual(huge[R1].score, 1)

    def test_year_window(self):
        early, _ = rubric(with_fields(invoice_date="1999-12-01", due_date="1999-12-31"))
        self.assertEqual((early[R1].score, early[R1].tags), (0, ("IMPLAUSIBLE_VALUE",)))
        late, _ = rubric(with_fields(invoice_date="2101-01-01", due_date="2101-01-31"))
        self.assertEqual(late[R1].score, 0)

    def test_non_iso_dates_and_wrong_types_are_skipped_not_scored(self):
        got, out = rubric(with_fields(invoice_date="01/03/2026", due_date="31/03/2026", subtotal="100"))
        # Nothing structurally usable is left for R1 except no checks at all -> no R1 finding.
        self.assertNotIn(R1, got)
        self.assertTrue(any(s.scope == R1 for s in out.skipped))


class R2CompletenessTests(unittest.TestCase):
    def test_each_required_field_missing_scores_zero(self):
        for name in load_schema("record")["required"]:
            with self.subTest(field=name):
                f = rubric(with_fields(**{name: DROP}))[0][R2]
                self.assertEqual((f.score, f.field, f.tags), (0, name, ("INCOMPLETE_STRUCTURE",)))
                self.assertIn("missing", f.evidence)

    def test_empty_blank_and_null_values_count_as_empty(self):
        for value in ("", "   ", None):
            with self.subTest(value=value):
                f = rubric(with_fields(vendor_name=value))[0][R2]
                self.assertEqual((f.score, f.field), (0, "vendor_name"))
                self.assertIn("empty", f.evidence)

    def test_several_missing_fields_are_all_listed(self):
        f = rubric(with_fields(tax_amount=DROP, currency=DROP))[0][R2]
        self.assertIn("tax_amount", f.evidence)
        self.assertIn("currency", f.evidence)

    def test_zero_is_not_empty(self):
        got, _ = rubric(with_fields(tax_amount=0.0, total=100.0))
        self.assertEqual(got[R2].score, 2)


class R3ConsistencyTests(unittest.TestCase):
    def test_total_tolerance_bands(self):
        expected = {114.0: 2, 114.01: 2, 113.99: 2, 114.05: 1, 114.10: 1, 114.11: 0, 120.0: 0}
        for total, score in expected.items():
            with self.subTest(total=total):
                self.assertEqual(rubric(with_fields(total=total))[0][R3].score, score)

    def test_date_order(self):
        same_day, _ = rubric(with_fields(due_date="2026-03-01"))
        self.assertEqual(same_day[R3].score, 2)
        before, _ = rubric(with_fields(due_date="2026-02-28"))
        self.assertEqual((before[R3].score, before[R3].field), (0, "due_date"))

    def test_both_inconsistencies_report_both_in_evidence(self):
        got, _ = rubric(with_fields(total=999.0, due_date="2026-02-01"))
        self.assertEqual(got[R3].tags, ("DOMAIN_RULE_VIOLATION", "INCONSISTENT_TOTALS"))
        self.assertIn("999.00", got[R3].evidence)
        self.assertIn("before invoice_date", got[R3].evidence)

    def test_partially_checkable_record_is_scored_and_says_what_was_not_checked(self):
        got, _ = rubric(with_fields(total="114.00"))
        self.assertEqual(got[R3].score, 2)  # date order still checked
        self.assertIn("Not checked: total not checked", got[R3].evidence)


class R4AmbiguityTests(unittest.TestCase):
    def test_nothing_ambiguous_scores_two(self):
        f = rubric(dict(GOOD))[0][R4]
        self.assertEqual(f.score, 2)
        self.assertIn("no ambiguous dates", f.evidence)

    def test_ambiguous_output_date_kept_raw_scores_zero(self):
        f = rubric(with_fields(invoice_date="03/04/2026"))[0][R4]
        self.assertEqual(f.score, 0)
        self.assertEqual(f.field, "invoice_date")
        self.assertEqual(set(f.tags), {"AMBIGUITY_UNRESOLVED", "NON_STANDARD_FORMAT"})
        self.assertIn("2026-04-03", f.evidence)
        self.assertIn("2026-03-04", f.evidence)

    def test_unambiguous_non_iso_output_date_scores_one(self):
        for value in ("25/12/2026", "05/05/2026", "25.12.2026"):
            with self.subTest(value=value):
                f = rubric(with_fields(invoice_date=value))[0][R4]
                self.assertEqual((f.score, f.tags), (1, ("NON_STANDARD_FORMAT",)))

    def test_ambiguous_source_date_resolved_without_a_flag_scores_one(self):
        source = "Vendor: Nile Supplies Co\nDate: 03/04/2026\nDue Date: 2026-05-03"
        for chosen in ("2026-04-03", "2026-03-04"):
            with self.subTest(chosen=chosen):
                got, _ = rubric(with_fields(invoice_date=chosen, due_date="2026-05-03"), source=source)
                self.assertEqual((got[R4].score, got[R4].tags), (1, ("AMBIGUITY_UNRESOLVED",)))
                self.assertIn("03/04/2026", got[R4].evidence)
                self.assertIn(chosen, got[R4].evidence)

    def test_ambiguous_source_date_with_matching_neither_reading_scores_zero(self):
        source = "Date: 03/04/2026"
        got, _ = rubric(with_fields(invoice_date="2026-06-01", due_date="2026-06-30"), source=source)
        self.assertEqual((got[R4].score, got[R4].tags), (0, ("EDGE_CASE_MISMATCH",)))

    def test_unambiguous_slash_date_in_source_is_not_an_edge_case(self):
        source = "Date: 25/12/2026"
        got, _ = rubric(with_fields(invoice_date="2026-12-25", due_date="2027-01-24"), source=source)
        self.assertEqual(got[R4].score, 2)

    def test_same_day_and_month_is_not_ambiguous(self):
        got, _ = rubric(with_fields(invoice_date="2026-05-05"), source="Date: 05/05/2026")
        self.assertEqual(got[R4].score, 2)

    def test_without_source_text_only_the_output_is_judged(self):
        got, out = rubric(dict(GOOD), source=None)
        self.assertEqual(got[R4].score, 2)
        self.assertIn("the output", got[R4].evidence)

    def test_worst_check_wins_and_all_problems_are_reported(self):
        source = "Date: 03/04/2026"
        got, _ = rubric(with_fields(invoice_date="03/04/2026", due_date="2026-06-30"), source=source)
        self.assertEqual(got[R4].score, 0)


class RubricConfigTests(unittest.TestCase):
    def raw(self):
        return json.loads(DEFAULT_CONFIG_PATH.read_text())

    def test_default_config_loads_with_documented_values(self):
        cfg = load_rubric_config()
        self.assertEqual((cfg.payment_terms_typical_min_days, cfg.payment_terms_typical_max_days), (15, 60))
        self.assertEqual([float(r) for r in cfg.tax_rates_typical], [0.0, 0.05, 0.14, 0.20])

    def test_every_threshold_has_a_rationale_and_no_threshold_is_unknown(self):
        raw = self.raw()
        self.assertEqual(set(raw["thresholds"]), set(REQUIRED_KEYS))
        for name, entry in raw["thresholds"].items():
            self.assertTrue(entry["rationale"].strip(), name)

    def test_every_threshold_is_named_in_the_rubric_spec(self):
        spec = (ROOT / "docs/spec/quality-rubric.md").read_text()
        for name in REQUIRED_KEYS:
            self.assertIn(name, spec, f"{name} is not documented in docs/spec/quality-rubric.md")

    def test_config_changes_change_scores(self):
        raw = self.raw()
        raw["thresholds"]["payment_terms_typical_min_days"]["value"] = 10
        cfg = parse_rubric_config(raw)
        self.assertEqual(rubric(invoice_with_terms(14), config=cfg)[0][R1].score, 2)
        self.assertEqual(rubric(invoice_with_terms(14))[0][R1].score, 1)  # default config unchanged
        raw2 = self.raw()
        raw2["thresholds"]["tax_rates_typical"]["value"].append(0.10)
        self.assertEqual(rubric(with_fields(tax_amount=10.0, total=110.0), config=parse_rubric_config(raw2))[0][R1].score, 2)

    def test_loader_rejects_bad_configs(self):
        def broken(mutator):
            raw = self.raw()
            mutator(raw)
            return raw
        cases = {
            "missing threshold": lambda r: r["thresholds"].pop("total_tolerance"),
            "unknown threshold": lambda r: r["thresholds"].update(extra={"value": 1, "rationale": "x"}),
            "no rationale": lambda r: r["thresholds"]["total_tolerance"].pop("rationale"),
            "blank rationale": lambda r: r["thresholds"]["total_tolerance"].update(rationale="  "),
            "wrong type": lambda r: r["thresholds"]["total_tolerance"].update(value="0.01"),
            "negative": lambda r: r["thresholds"]["total_tolerance"].update(value=-1),
            "bad terms order": lambda r: r["thresholds"]["payment_terms_typical_max_days"].update(value=5),
            "bad total order": lambda r: r["thresholds"]["total_minor_tolerance"].update(value=0.001),
            "bad year order": lambda r: r["thresholds"]["invoice_year_min"].update(value=2200),
            "rate above cap": lambda r: r["thresholds"]["tax_rates_typical"].update(value=[0.5]),
            "empty rates": lambda r: r["thresholds"]["tax_rates_typical"].update(value=[]),
            "no thresholds": lambda r: r.pop("thresholds"),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name), self.assertRaises(RubricConfigError):
                parse_rubric_config(broken(mutate))

    def test_loader_reports_missing_and_invalid_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RubricConfigError):
                load_rubric_config(Path(tmp) / "nope.json")
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json")
            with self.assertRaises(RubricConfigError):
                load_rubric_config(bad)


if __name__ == "__main__":
    unittest.main()
