"""Label import, agreement metrics (checked against hand-computed values) and the label sheet.
All labels in these tests are SYNTHETIC; the repository ships no real human labels."""
import json
import tempfile
import unittest
from pathlib import Path

from evalhelpers import fixture_evaluations
from extracteval.analysis import LabelError, Labeler, build_label_sheet, cohen_kappa, compare, load_labels, select_label_sample
from extracteval.analysis.labels import SMALL_SAMPLE, agreement_summary, label_disagreements, _confusion
from extracteval.evaluators import make_finding

R1, R2, R3, R4 = ("R1_VALUE_PLAUSIBILITY", "R2_STRUCTURAL_COMPLETENESS", "R3_DOMAIN_CONSISTENCY", "R4_AMBIGUITY_HANDLING")


def label(rid, criterion, score, evaluator="human", tags=(), evidence="because"):
    return {"record_id": rid, "layer": "quality_rubric", "criterion": criterion, "score": score,
            "evaluator": evaluator, "evidence": evidence, "tags": list(tags)}


def write_labels(dirpath, name, rows):
    path = Path(dirpath) / f"{name}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def labeler(name, scores, evaluator="human"):
    lab = Labeler(name, evaluator)
    for (rid, crit), score in scores.items():
        lab.items[(rid, crit)] = make_finding(rid, "quality_rubric", crit, score, f"{name} says {score}", evaluator=evaluator)
    return lab


class KappaTests(unittest.TestCase):
    def test_binary_example_with_known_value(self):
        # 20 both-2, 15 both-0, 5 (A=2,B=0), 10 (A=0,B=2): po=.7, pe=.5*.6+.5*.4=.5, kappa=.4
        pairs = [(2, 2)] * 20 + [(0, 0)] * 15 + [(2, 0)] * 5 + [(0, 2)] * 10
        m = _confusion(pairs)
        self.assertAlmostEqual(cohen_kappa(m), 0.4)
        self.assertAlmostEqual(cohen_kappa(m, weighted=True), 0.4)  # binary 0/2: weighted equals unweighted

    def test_three_level_example_with_known_values(self):
        # items (A,B): (2,2) (1,2) (0,0) (0,1). po=.5, pe=5/16 -> kappa=3/11
        m = _confusion([(2, 2), (1, 2), (0, 0), (0, 1)])
        self.assertAlmostEqual(cohen_kappa(m), 3 / 11)
        # quadratic weights d=((i-j)/2)^2: observed=(.25+.25)/4=.125, expected=6.5/16=.40625 -> 1-.125/.40625 = 9/13
        self.assertAlmostEqual(cohen_kappa(m, weighted=True), 9 / 13)

    def test_perfect_and_worst_agreement(self):
        self.assertAlmostEqual(cohen_kappa(_confusion([(2, 2), (1, 1), (0, 0), (2, 2)])), 1.0)
        self.assertAlmostEqual(cohen_kappa(_confusion([(2, 0), (0, 2)])), -1.0)

    def test_undefined_cases_return_none(self):
        self.assertIsNone(cohen_kappa(_confusion([])))
        all_twos = _confusion([(2, 2)] * 10)
        self.assertIsNone(cohen_kappa(all_twos))
        self.assertIsNone(cohen_kappa(all_twos, weighted=True))

    def test_one_constant_rater_against_a_varying_one_is_zero_not_undefined(self):
        m = _confusion([(2, 2)] * 9 + [(2, 1)])  # A always 2, B varies: po = pe = .9
        self.assertAlmostEqual(cohen_kappa(m), 0.0)
        self.assertAlmostEqual(cohen_kappa(m, weighted=True), 0.0)


class CompareTests(unittest.TestCase):
    def test_exact_agreement_items_and_unmatched_counts(self):
        a = {("R1", R1): 2, ("R1", R2): 2, ("R2", R1): 0, ("R3", R1): 1}
        b = {("R1", R1): 2, ("R1", R2): 1, ("R2", R1): 0, ("R9", R1): 2}
        out = compare("rule", a, "ann", b)
        self.assertEqual((out["items"], out["only_a"], out["only_b"]), (3, 1, 1))
        self.assertAlmostEqual(out["exact_agreement"], 2 / 3, places=4)
        by = {c["criterion"]: (c["items"], c["agreed"]) for c in out["per_criterion"]}
        self.assertEqual(by[R1], (2, 2))
        self.assertEqual(by[R2], (1, 0))

    def test_small_sample_and_undefined_kappa_are_called_out(self):
        scores = {(f"R{i}", R1): 2 for i in range(5)}
        out = compare("a", scores, "b", dict(scores))
        self.assertNotIn("kappa", out)
        self.assertEqual(out["exact_agreement"], 1.0)
        joined = " ".join(out["notes"])
        self.assertIn("indicative", joined)
        self.assertIn("undefined", joined)

    def test_no_shared_items(self):
        out = compare("a", {("R1", R1): 2}, "b", {("R2", R1): 2})
        self.assertEqual((out["items"], out["exact_agreement"]), (0, 0.0))
        self.assertIn("no items scored by both raters", out["notes"])

    def test_large_sample_has_no_small_sample_note_and_defined_kappa(self):
        keys = [(f"R{i}", R1) for i in range(SMALL_SAMPLE)]
        a = {k: (0 if i % 3 == 0 else 2) for i, k in enumerate(keys)}
        b = {k: (0 if i % 4 == 0 else 2) for i, k in enumerate(keys)}
        out = compare("a", a, "b", b)
        self.assertEqual(out["notes"], [])
        self.assertIn("kappa", out)
        self.assertIn("weighted_kappa", out)


class LoadLabelsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def load(self, rows, name="ann"):
        return load_labels(write_labels(self.tmp.name, name, rows))

    def test_valid_labels_load_keyed_by_record_and_criterion_and_named_after_the_file(self):
        lab = self.load([label("INV-1", R1, 2), label("INV-1", R3, 0, tags=["INCONSISTENT_TOTALS"])])
        self.assertEqual((lab.name, lab.evaluator, len(lab.items)), ("ann", "human", 2))
        self.assertEqual(lab.items[("INV-1", R3)].tags, ("INCONSISTENT_TOTALS",))

    def test_llm_labels_are_accepted(self):
        self.assertEqual(self.load([label("INV-1", R1, 1, evaluator="llm")], "judge").evaluator, "llm")

    def test_invalid_labels_are_rejected_with_the_line_number(self):
        bad = {
            "rule evaluator": label("INV-1", R1, 2, evaluator="rule"),
            "wrong layer": {**label("INV-1", R1, 2), "layer": "schema"},
            "unknown criterion": label("INV-1", "R9_MADE_UP", 2),
            "non rubric criterion": label("INV-1", "SCHEMA_VALID", 2),
            "score out of range": label("INV-1", R1, 3),
            "empty evidence": label("INV-1", R1, 2, evidence=""),
            "failure class as rubric tag": label("INV-1", R2, 0, tags=["MISSING_FIELD"]),
            "extra key": {**label("INV-1", R1, 2), "labeler": "ann"},
        }
        for name, row in bad.items():
            with self.subTest(case=name), self.assertRaises(LabelError) as ctx:
                self.load([label("INV-0", R1, 2), row])
            self.assertIn("line 2", str(ctx.exception))

    def test_duplicates_mixed_types_bad_json_empty_and_missing_files(self):
        with self.assertRaisesRegex(LabelError, "duplicate"):
            self.load([label("INV-1", R1, 2), label("INV-1", R1, 1)])
        with self.assertRaisesRegex(LabelError, "one labeler type"):
            self.load([label("INV-1", R1, 2), label("INV-2", R1, 2, evaluator="llm")])
        path = Path(self.tmp.name) / "broken.jsonl"
        path.write_text("{not json\n")
        with self.assertRaises(LabelError):
            load_labels(path)
        empty = Path(self.tmp.name) / "empty.jsonl"
        empty.write_text("\n")
        with self.assertRaisesRegex(LabelError, "no labels"):
            load_labels(empty)
        with self.assertRaisesRegex(LabelError, "not found"):
            load_labels(Path(self.tmp.name) / "missing.jsonl")


class AgreementAndDisagreementTests(unittest.TestCase):
    def setUp(self):
        self.rule = [f for e in fixture_evaluations().values() for f in e.findings if f.layer == "quality_rubric"]

    def test_pairs_are_rule_vs_each_labeler_then_labeler_vs_labeler(self):
        rule_scores = {(f.record_id, f.criterion): f.score for f in self.rule}
        ann = labeler("ann", rule_scores)
        bob = labeler("bob", rule_scores)
        summary = agreement_summary(self.rule, [ann, bob])
        self.assertEqual([(p["a"], p["b"]) for p in summary["pairs"]], [("rule", "ann"), ("rule", "bob"), ("ann", "bob")])
        self.assertTrue(all(p["exact_agreement"] == 1.0 for p in summary["pairs"]))
        self.assertEqual(summary["labelers"][0], {"name": "ann", "evaluator": "human", "labels": len(rule_scores)})

    def test_label_that_differs_from_the_rule_is_listed_with_both_evidence_texts(self):
        flagged = next(f for f in self.rule if f.score == 0)
        key = (flagged.record_id, flagged.criterion)
        ann = labeler("ann", {key: 2})  # the human disagrees with the rule
        rows = label_disagreements(self.rule, [ann])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["record_id"], row["criterion"], row["rule_score"], row["label_score"], row["labeler"]),
                         (key[0], key[1], 0, 2, "ann"))
        self.assertEqual(row["rule_evidence"], flagged.evidence)
        self.assertEqual(row["label_evidence"], "ann says 2")
        self.assertEqual(label_disagreements(self.rule, [labeler("same", {key: 0})]), [])

    def test_labels_on_items_the_rule_did_not_score_are_not_disagreements(self):
        ann = labeler("ann", {("INV-100008", R1): 0})  # truncated record: rubric emitted nothing
        self.assertEqual(label_disagreements(self.rule, [ann]), [])
        pair = agreement_summary(self.rule, [ann])["pairs"][0]
        self.assertEqual((pair["items"], pair["only_b"]), (0, 1))


class LabelSampleTests(unittest.TestCase):
    def setUp(self):
        evals = fixture_evaluations()
        self.ids = list(evals)
        self.findings = [f for e in evals.values() for f in e.findings]
        self.flagged = {f.record_id for f in self.findings if f.layer == "quality_rubric" and f.score < 2}

    def test_sample_is_deterministic_sorted_unique_and_the_right_size(self):
        a = select_label_sample(self.findings, self.ids, 10, seed=7)
        self.assertEqual(a, select_label_sample(self.findings, self.ids, 10, seed=7))
        self.assertEqual((len(a), len(set(a)), a), (10, 10, sorted(a)))
        self.assertNotEqual(a, select_label_sample(self.findings, self.ids, 10, seed=8))

    def test_sample_is_stratified_toward_flagged_records(self):
        self.assertEqual(len(self.flagged), 4)
        for seed in range(5):
            chosen = select_label_sample(self.findings, self.ids, 6, seed=seed)
            self.assertEqual(len(set(chosen) & self.flagged), 3)  # half of 6

    def test_edge_sizes(self):
        self.assertEqual(select_label_sample(self.findings, self.ids, 99), sorted(self.ids))
        self.assertEqual(len(select_label_sample(self.findings, self.ids, 1)), 1)
        with self.assertRaises(ValueError):
            select_label_sample(self.findings, self.ids, 0)
        few_flagged = select_label_sample(self.findings, self.ids, 19, seed=3)  # tops up from both strata
        self.assertEqual(len(few_flagged), 19)

    def test_sheet_never_shows_rule_scores_or_evidence(self):
        rows = [{"record_id": "INV-1", "source_text": "src", "model_output": "out"}]
        line = json.loads(build_label_sheet(rows))
        self.assertEqual(set(line), {"record_id", "source_text", "model_output", "criteria", "how_to_return"})
        self.assertEqual({c["criterion"] for c in line["criteria"]}, {R1, R2, R3, R4})
        self.assertIn("human", line["how_to_return"])
        for f in self.findings:
            if f.layer == "quality_rubric" and f.score < 2:
                self.assertNotIn(f.evidence, build_label_sheet(rows))


if __name__ == "__main__":
    unittest.main()
