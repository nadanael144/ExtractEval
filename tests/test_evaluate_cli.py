import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from evalhelpers import FIXTURES, ROOT, SOURCES
from extracteval.cli import main
from extracteval.contracts import load_schema
from extracteval.evaluators import load_inputs
from extracteval.schema import validate_instance


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


class EvaluateCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmp_path = Path(self.tmp.name)
        code, _, _ = run_cli("run", "--provider", "replay", "--fixtures", str(FIXTURES),
                             "--sources", str(SOURCES), "--out", str(self.tmp_path / "run"))
        self.assertEqual(code, 0)
        self.responses = self.tmp_path / "run" / "responses.jsonl"

    def evaluate(self, out_name="eval", *extra):
        return run_cli("evaluate", "--responses", str(self.responses), "--sources", str(SOURCES),
                       "--out", str(self.tmp_path / out_name), *extra)

    def test_end_to_end_writes_valid_findings_and_a_manifest_without_a_blended_score(self):
        code, stdout, _ = self.evaluate()
        self.assertEqual(code, 0)
        out = self.tmp_path / "eval"
        findings = [json.loads(l) for l in (out / "findings.jsonl").read_text().splitlines()]
        schema = load_schema("finding")
        self.assertGreater(len(findings), 400)
        self.assertTrue(all(validate_instance(f, schema) == [] for f in findings))
        manifest = json.loads((out / "evaluation_manifest.json").read_text())
        self.assertEqual(manifest["records"], 20)
        self.assertEqual(manifest["findings"], len(findings))
        self.assertEqual(set(manifest["score_counts_by_layer"]),
                         {"schema", "grounding", "field_match", "quality_rubric"})
        total = sum(sum(c.values()) for c in manifest["score_counts_by_layer"].values())
        self.assertEqual(total, len(findings))
        self.assertFalse({"score", "overall", "total_score"} & set(manifest))
        self.assertIn("quality_rubric", stdout)
        skips = [json.loads(l) for l in (out / "skipped_checks.jsonl").read_text().splitlines()]
        self.assertTrue(all({"record_id", "layer", "scope", "reason"} <= set(s) for s in skips))
        self.assertEqual(sum(manifest["skipped_checks_by_layer"].values()), len(skips))

    def test_output_is_byte_for_byte_reproducible(self):
        self.evaluate("a")
        self.evaluate("b")
        for name in ("findings.jsonl", "skipped_checks.jsonl", "evaluation_manifest.json"):
            self.assertEqual((self.tmp_path / "a" / name).read_bytes(), (self.tmp_path / "b" / name).read_bytes())

    def test_rubric_config_override_and_bad_config(self):
        raw = json.loads((ROOT / "config/rubric_config.json").read_text())
        raw["thresholds"]["payment_terms_possible_max_days"]["value"] = 1000  # 400-day due date becomes "possible"
        custom = self.tmp_path / "custom.json"
        custom.write_text(json.dumps(raw))
        self.assertEqual(self.evaluate("default")[0], 0)
        self.assertEqual(self.evaluate("custom", "--rubric-config", str(custom))[0], 0)

        def r1_scores(name):
            return {f["record_id"]: f["score"] for f in map(json.loads, (self.tmp_path / name / "findings.jsonl").read_text().splitlines())
                    if f["criterion"] == "R1_VALUE_PLAUSIBILITY"}
        self.assertEqual(r1_scores("default")["INV-100004"], 0)
        self.assertEqual(r1_scores("custom")["INV-100004"], 1)
        bad = self.tmp_path / "bad.json"
        bad.write_text(json.dumps({"thresholds": {}}))
        code, _, err = self.evaluate("x", "--rubric-config", str(bad))
        self.assertEqual(code, 2)
        self.assertIn("missing thresholds", err)

    def test_derived_fields_flag(self):
        self.assertEqual(self.evaluate("derived", "--derived-fields", "total")[0], 0)
        findings = [json.loads(l) for l in (self.tmp_path / "derived" / "findings.jsonl").read_text().splitlines()]
        totals = [f for f in findings if f["layer"] == "grounding" and f.get("field") == "total"]
        self.assertTrue(all("derived" in f["evidence"] for f in totals))
        code, _, err = self.evaluate("bad", "--derived-fields", "vendor_name")
        self.assertEqual(code, 2)  # an unsupported derived field is a loud error, not a silent skip
        self.assertIn("no derived-field rule", err)

    def test_missing_files_and_unknown_records_exit_with_error_code(self):
        code, _, err = run_cli("evaluate", "--responses", str(self.tmp_path / "nope.jsonl"), "--sources", str(SOURCES),
                               "--out", str(self.tmp_path / "e"))
        self.assertEqual(code, 2)
        orphan = self.tmp_path / "orphan.jsonl"
        orphan.write_text(json.dumps({"record_id": "INV-999999", "parsed": None, "error": None}) + "\n")
        code, _, err = run_cli("evaluate", "--responses", str(orphan), "--sources", str(SOURCES), "--out", str(self.tmp_path / "e"))
        self.assertEqual(code, 2)
        self.assertIn("INV-999999", err)

    def test_load_inputs_joins_run_output_with_source_and_gold(self):
        inputs = {i.record_id: i for i in load_inputs(self.responses, SOURCES)}
        self.assertEqual(len(inputs), 20)
        self.assertIn("Invoice No: INV-100001", inputs["INV-100001"].source_text)
        self.assertEqual(inputs["INV-100001"].gold["vendor_name"], "Delta Office Systems")
        self.assertIsNotNone(inputs["INV-100001"].parsed)
        self.assertIsNone(inputs["INV-100008"].parsed)  # truncated fixture


if __name__ == "__main__":
    unittest.main()
