import unittest

from extracteval import reasons as R
from extracteval.contracts import load_schema
from extracteval.schema import SUPPORTED_KEYWORDS, unsupported_keywords, validate_instance

GOOD = {
    "invoice_id": "INV-100001", "vendor_name": "Nile Supplies Co",
    "invoice_date": "2026-03-01", "due_date": "2026-03-31", "currency": "USD",
    "subtotal": 100.0, "tax_amount": 14.0, "total": 114.0,
}


def codes(record, schema=None):
    return {i.code for i in validate_instance(record, schema or load_schema("record"))}


class SchemaTests(unittest.TestCase):
    def test_contracts_only_use_supported_keywords(self):
        for name in ("record", "finding", "results"):
            self.assertEqual(unsupported_keywords(load_schema(name)), [], name)
        self.assertIn("pattern", SUPPORTED_KEYWORDS)

    def test_valid_record_has_no_issues(self):
        self.assertEqual(codes(GOOD), set())

    def test_each_keyword_maps_to_its_reason_code(self):
        cases = {
            R.MISSING_FIELD: {k: v for k, v in GOOD.items() if k != "currency"},
            R.WRONG_TYPE: {**GOOD, "total": "114"},
            R.ENUM_VIOLATION: {**GOOD, "currency": "usd"},
            R.INVALID_FORMAT: {**GOOD, "invoice_id": "INV-1"},
            R.OUT_OF_RANGE: {**GOOD, "subtotal": -1.0},
            R.UNKNOWN_FIELD: {**GOOD, "notes": "x"},
        }
        for code, record in cases.items():
            with self.subTest(code=code):
                self.assertIn(code, codes(record))

    def test_booleans_are_not_numbers(self):
        self.assertEqual(codes({**GOOD, "total": True}), {R.WRONG_TYPE})

    def test_impossible_calendar_date_is_rejected(self):
        self.assertEqual(codes({**GOOD, "invoice_date": "2026-02-30"}), {R.INVALID_FORMAT})

    def test_array_items_are_validated_with_indexed_paths(self):
        schema = {"type": "array", "items": {"type": "string", "pattern": "^[A-Z]+$"}}
        issues = validate_instance(["OK", "bad"], schema)
        self.assertEqual([i.field for i in issues], ["$[1]"])

    def test_unsupported_type_fails_loudly(self):
        with self.assertRaises(ValueError):
            validate_instance(1, {"type": "tuple"})


if __name__ == "__main__":
    unittest.main()
