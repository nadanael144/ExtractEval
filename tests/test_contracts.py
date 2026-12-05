import json
import unittest
from pathlib import Path

from extracteval.contracts import load_schema, load_taxonomy
from extracteval.reasons import INGEST_REASON_CODES
from extracteval.schema import validate_instance

ROOT = Path(__file__).resolve().parents[1]


class ContractTests(unittest.TestCase):
    def test_taxonomy_ingest_codes_match_code(self):
        self.assertEqual(set(load_taxonomy()["ingest_reason_codes"]), set(INGEST_REASON_CODES))

    def test_every_review_tag_maps_to_a_known_failure_class(self):
        tax = load_taxonomy()
        self.assertTrue(set(tax["review_tags"].values()) <= set(tax["failure_classes"]))

    def test_example_findings_satisfy_the_finding_contract(self):
        findings = json.loads((ROOT / "docs/examples/finding.example.json").read_text())
        schema, tags = load_schema("finding"), load_taxonomy()["review_tags"]
        criteria = set(load_taxonomy()["rubric_criteria"])
        self.assertGreaterEqual(len(findings), 3)
        for f in findings:
            with self.subTest(criterion=f["criterion"]):
                self.assertEqual(validate_instance(f, schema), [])
                self.assertTrue(set(f["tags"]) <= set(tags))
                if f["layer"] == "quality_rubric":
                    self.assertIn(f["criterion"], criteria)

    def test_finding_contract_rejects_bad_findings(self):
        schema = load_schema("finding")
        bad = {"record_id": "INV-100001", "layer": "vibes", "criterion": "r1", "score": 5,
               "evaluator": "rule", "evidence": "", "tags": ["lowercase"]}
        self.assertGreaterEqual(len(validate_instance(bad, schema)), 5)


if __name__ == "__main__":
    unittest.main()
