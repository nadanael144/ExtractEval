import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from evalhelpers import FIXTURES, ROOT, SOURCES
from extracteval.analysis import render_report
from extracteval.cli import main
from extracteval.contracts import load_schema
from extracteval.schema import validate_instance


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


def label_row(rid, criterion, score, evaluator="human"):
    return {"record_id": rid, "layer": "quality_rubric", "criterion": criterion, "score": score,
            "evaluator": evaluator, "evidence": "synthetic test label", "tags": []}


class ReportCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        self.assertEqual(run_cli("run", "--provider", "replay", "--fixtures", FIXTURES, "--sources", SOURCES, "--out", self.t / "run")[0], 0)
        self.responses = self.t / "run" / "responses.jsonl"
        self.manifest = self.t / "run" / "run_manifest.json"
        self.assertEqual(run_cli("evaluate", "--responses", self.responses, "--sources", SOURCES, "--out", self.t / "eval")[0], 0)

    def report(self, out="report", *extra):
        return run_cli("report", "--eval", self.t / "eval", "--responses", self.responses, "--sources", SOURCES,
                       "--out", self.t / out, *extra)

    def rule_rubric_scores(self):
        rows = [json.loads(l) for l in (self.t / "eval" / "findings.jsonl").read_text().splitlines()]
        return {(r["record_id"], r["criterion"]): r["score"] for r in rows if r["layer"] == "quality_rubric"}

    def write_labels(self, name, scores, evaluator="human"):
        path = self.t / f"{name}.jsonl"
        path.write_text("".join(json.dumps(label_row(r, c, s, evaluator)) + "\n" for (r, c), s in sorted(scores.items())))
        return path

    def test_report_writes_a_valid_results_json_and_a_report_derived_from_it(self):
        code, stdout, _ = self.report("report", "--run-manifest", self.manifest)
        self.assertEqual(code, 0)
        results = json.loads((self.t / "report" / "results.json").read_text())
        self.assertEqual(validate_instance(results, load_schema("results")), [])
        self.assertEqual((self.t / "report" / "evaluation_report.md").read_text(), render_report(results))
        self.assertIn("not measured", stdout)
        self.assertIn("quality_rubric", stdout)
        self.assertTrue(results["run"]["simulated"])

    def test_without_a_run_manifest_provenance_is_marked_unknown(self):
        self.assertEqual(self.report("noman")[0], 0)
        results = json.loads((self.t / "noman" / "results.json").read_text())
        self.assertNotIn("run", results)
        self.assertIn("Run provenance: not supplied", (self.t / "noman" / "evaluation_report.md").read_text())

    def test_output_is_byte_for_byte_reproducible(self):
        self.report("a", "--run-manifest", self.manifest)
        self.report("b", "--run-manifest", self.manifest)
        for name in ("results.json", "evaluation_report.md"):
            self.assertEqual((self.t / "a" / name).read_bytes(), (self.t / "b" / name).read_bytes())

    def test_top_option(self):
        self.report("top2", "--top", 2)
        self.assertEqual(len(json.loads((self.t / "top2" / "results.json").read_text())["worst_examples"]), 2)

    def test_two_labelers_give_three_agreement_pairs_and_the_disagreement_is_listed(self):
        rule = self.rule_rubric_scores()
        flagged = next(k for k, s in rule.items() if s == 0)
        ann = self.write_labels("ann", dict(rule))
        bob = self.write_labels("bob", {**rule, flagged: 2})  # SYNTHETIC: bob disagrees with the rule on one item
        code, stdout, _ = self.report("labelled", "--labels", ann, bob)
        self.assertEqual(code, 0)
        results = json.loads((self.t / "labelled" / "results.json").read_text())
        self.assertIn("measured", stdout)
        self.assertEqual([(p["a"], p["b"]) for p in results["agreement"]["pairs"]], [("rule", "ann"), ("rule", "bob"), ("ann", "bob")])
        self.assertEqual(results["agreement"]["pairs"][0]["exact_agreement"], 1.0)
        self.assertLess(results["agreement"]["pairs"][1]["exact_agreement"], 1.0)
        rows = [d for d in results["disagreements"] if d["kind"] == "LABEL_DIFFERS_FROM_RULE"]
        self.assertEqual([(d["record_id"], d["criterion"], d["labeler"], d["label_score"]) for d in rows], [(*flagged, "bob", 2)])
        self.assertIn("| rule vs bob |", (self.t / "labelled" / "evaluation_report.md").read_text())

    def test_llm_labels_are_reported_as_llm(self):
        path = self.write_labels("judge", self.rule_rubric_scores(), evaluator="llm")
        self.report("llm", "--labels", path)
        results = json.loads((self.t / "llm" / "results.json").read_text())
        self.assertEqual(results["agreement"]["labelers"][0]["evaluator"], "llm")

    def test_bad_inputs_exit_with_code_two_and_a_message(self):
        bad_label = self.t / "bad.jsonl"
        bad_label.write_text(json.dumps({**label_row("INV-100001", "R1_VALUE_PLAUSIBILITY", 2), "evaluator": "rule"}) + "\n")
        ghost = self.write_labels("ghost", {("INV-999999", "R1_VALUE_PLAUSIBILITY"): 2})
        cases = {
            "invalid label file": (["--labels", bad_label], "evaluator must be"),
            "labels for unknown record": (["--labels", ghost], "INV-999999"),
            "missing labels file": (["--labels", self.t / "nope.jsonl"], "not found"),
            "missing run manifest": (["--run-manifest", self.t / "nope.json"], "not found"),
        }
        for name, (extra, message) in cases.items():
            with self.subTest(case=name):
                code, _, err = self.report("bad", *extra)
                self.assertEqual(code, 2)
                self.assertIn(message, err)
        code, _, err = run_cli("report", "--eval", self.t / "missing_dir", "--responses", self.responses, "--sources", SOURCES, "--out", self.t / "x")
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    def test_eval_dir_that_does_not_match_the_responses_is_rejected(self):
        half = self.t / "half.jsonl"
        lines = self.responses.read_text().splitlines()
        half.write_text("\n".join(lines[:10]) + "\n")
        code, _, err = run_cli("report", "--eval", self.t / "eval", "--responses", half, "--sources", SOURCES, "--out", self.t / "x")
        self.assertEqual(code, 2)
        self.assertIn("do not match", err)
        run_cli("evaluate", "--responses", half, "--sources", SOURCES, "--out", self.t / "eval_half")
        code, _, err = run_cli("report", "--eval", self.t / "eval_half", "--responses", self.responses, "--sources", SOURCES, "--out", self.t / "y")
        self.assertEqual(code, 2)
        self.assertIn("no findings", err)

    def test_findings_from_non_rule_evaluators_in_the_eval_dir_are_rejected(self):
        findings = self.t / "eval" / "findings.jsonl"
        row = label_row("INV-100001", "R1_VALUE_PLAUSIBILITY", 2)
        findings.write_text(findings.read_text() + json.dumps(row) + "\n")
        code, _, err = self.report("x")
        self.assertEqual(code, 2)
        self.assertIn("--labels", err)


class LabelSheetCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        run_cli("run", "--provider", "replay", "--fixtures", FIXTURES, "--sources", SOURCES, "--out", self.t / "run")
        self.responses = self.t / "run" / "responses.jsonl"
        run_cli("evaluate", "--responses", self.responses, "--sources", SOURCES, "--out", self.t / "eval")

    def sheet(self, out="labels", *extra):
        return run_cli("label-sheet", "--eval", self.t / "eval", "--responses", self.responses, "--sources", SOURCES,
                       "--out", self.t / out, *extra)

    def test_sheet_has_source_and_model_output_but_no_rule_information(self):
        code, stdout, _ = self.sheet("labels", "--size", 6)
        self.assertEqual(code, 0)
        rows = [json.loads(l) for l in (self.t / "labels" / "label_sheet.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 6)
        self.assertEqual(len({r["record_id"] for r in rows}), 6)
        raw = (self.t / "labels" / "label_sheet.jsonl").read_text()
        findings = (self.t / "eval" / "findings.jsonl").read_text()
        for f in map(json.loads, findings.splitlines()):
            if f["layer"] == "quality_rubric" and f["score"] < 2:
                self.assertNotIn(f["evidence"], raw)
        for r in rows:
            self.assertIn("Invoice No" if "Invoice No" in r["source_text"] else "Ref INV", r["source_text"])
            self.assertTrue(r["model_output"])
            self.assertNotIn("gold", r)

    def test_sheet_is_deterministic_and_respects_size_and_seed(self):
        self.sheet("a", "--size", 8)
        self.sheet("b", "--size", 8)
        self.assertEqual((self.t / "a" / "label_sheet.jsonl").read_bytes(), (self.t / "b" / "label_sheet.jsonl").read_bytes())
        self.sheet("c", "--size", 8, "--seed", 99)
        self.assertNotEqual((self.t / "a" / "label_sheet.jsonl").read_bytes(), (self.t / "c" / "label_sheet.jsonl").read_bytes())

    def test_errors(self):
        self.assertEqual(self.sheet("x", "--size", 0)[0], 2)
        code, _, err = run_cli("label-sheet", "--eval", self.t / "nope", "--responses", self.responses, "--sources", SOURCES, "--out", self.t / "x")
        self.assertEqual(code, 2)


class CommittedSampleTests(unittest.TestCase):
    """docs/reports/eval_simulated_v1.* must equal what the pipeline produces from the committed fixtures."""

    def test_committed_sample_report_and_results_are_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            self.assertEqual(run_cli("run", "--provider", "replay", "--fixtures", FIXTURES, "--sources", SOURCES, "--out", t / "run")[0], 0)
            self.assertEqual(run_cli("evaluate", "--responses", t / "run" / "responses.jsonl", "--sources", SOURCES, "--out", t / "eval")[0], 0)
            self.assertEqual(run_cli("report", "--eval", t / "eval", "--responses", t / "run" / "responses.jsonl", "--sources", SOURCES,
                                     "--run-manifest", t / "run" / "run_manifest.json", "--out", t / "report")[0], 0)
            self.assertEqual((t / "report" / "evaluation_report.md").read_text(), (ROOT / "docs/reports/eval_simulated_v1.md").read_text(),
                             "regenerate docs/reports/eval_simulated_v1.md (see README)")
            self.assertEqual((t / "report" / "results.json").read_text(), (ROOT / "docs/reports/results_simulated_v1.json").read_text(),
                             "regenerate docs/reports/results_simulated_v1.json (see README)")

    def test_committed_results_satisfy_the_contract(self):
        results = json.loads((ROOT / "docs/reports/results_simulated_v1.json").read_text())
        self.assertEqual(validate_instance(results, load_schema("results")), [])
        self.assertNotIn("agreement", results)  # the repository ships no real labels


if __name__ == "__main__":
    unittest.main()
