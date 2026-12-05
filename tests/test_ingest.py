import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from extracteval import reasons as R
from extracteval.datagen import generate_all
from extracteval.ingest.pipeline import ingest_paths
from extracteval.ingest.report import write_outputs

ROOT = Path(__file__).resolve().parents[1]
GOOD = {
    "invoice_id": "INV-100001", "vendor_name": "Nile Supplies Co",
    "invoice_date": "2026-03-01", "due_date": "2026-03-31", "currency": "USD",
    "subtotal": 100.0, "tax_amount": 14.0, "total": 114.0,
}


def write_jsonl(tmp, name, lines):
    path = Path(tmp) / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class SeededDatasetTests(unittest.TestCase):
    def test_clean_gold_file_is_fully_accepted(self):
        result = ingest_paths([ROOT / "data/gold/invoices_clean.csv"])
        self.assertEqual((len(result.accepted), len(result.quarantined)), (20, 0))

    def test_every_seeded_malformed_case_gets_its_expected_reason(self):
        expected = json.loads((ROOT / "data/malformed/expected.json").read_text())
        result = ingest_paths([ROOT / "data/malformed/invoices_malformed.csv"])
        got = {q.line: q for q in result.quarantined}
        for line, info in expected["rows"].items():
            with self.subTest(case=info["case"]):
                self.assertIn(int(line), got)
                self.assertEqual(got[int(line)].reason_codes, info["expected_codes"])
        self.assertEqual(set(got), {int(k) for k in expected["rows"]})
        self.assertEqual(len(result.accepted), len(expected["accepted_lines"]))
        self.assertEqual(result.total_rows, len(result.accepted) + len(result.quarantined))

    def test_quarantine_keeps_raw_data_for_diagnosis(self):
        result = ingest_paths([ROOT / "data/malformed/invoices_malformed.csv"])
        self.assertTrue(all(q.raw for q in result.quarantined))

    def test_committed_data_matches_generator_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, path in generate_all(tmp, seed=7).items():
                committed = ROOT / "data" / path.relative_to(tmp)
                self.assertEqual(path.read_bytes(), committed.read_bytes(), name)


class LoaderTests(unittest.TestCase):
    def test_jsonl_parse_error_unknown_field_and_non_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_jsonl(tmp, "r.jsonl", [
                json.dumps(GOOD), "{not json", json.dumps({**GOOD, "invoice_id": "INV-100002", "notes": "x"}), "[1, 2]",
            ])
            result = ingest_paths([path])
        self.assertEqual(len(result.accepted), 1)
        codes = {q.line: q.reason_codes for q in result.quarantined}
        self.assertEqual(codes, {2: [R.PARSE_ERROR], 3: [R.UNKNOWN_FIELD], 4: [R.PARSE_ERROR]})

    def test_json_array_loader_and_bad_top_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok = Path(tmp) / "a.json"
            ok.write_text(json.dumps([GOOD, 5]), encoding="utf-8")
            bad = Path(tmp) / "b.json"
            bad.write_text('{"x": 1}', encoding="utf-8")
            result = ingest_paths([ok, bad])
        self.assertEqual(len(result.accepted), 1)
        self.assertEqual([q.reason_codes for q in result.quarantined], [[R.PARSE_ERROR], [R.PARSE_ERROR]])

    def test_csv_rejects_nan_and_inf(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "n.csv"
            path.write_text(
                "invoice_id,vendor_name,invoice_date,due_date,currency,subtotal,tax_amount,total\n"
                "INV-100001,Nile Supplies Co,2026-03-01,2026-03-31,USD,nan,0,0\n"
                "INV-100002,Nile Supplies Co,2026-03-01,2026-03-31,USD,inf,0,0\n", encoding="utf-8")
            result = ingest_paths([path])
        self.assertEqual([q.reason_codes for q in result.quarantined], [[R.WRONG_TYPE]] * 2)

    def test_xlsx_loader_converts_dates_and_numbers(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("openpyxl not installed")
        with tempfile.TemporaryDirectory() as tmp:
            wb = Workbook()
            ws = wb.active
            ws.append(list(GOOD))
            ws.append([GOOD["invoice_id"], GOOD["vendor_name"], date(2026, 3, 1), date(2026, 3, 31),
                       "USD", 100.0, 14.0, 114.0])
            path = Path(tmp) / "inv.xlsx"
            wb.save(path)
            result = ingest_paths([path])
        self.assertEqual(len(result.accepted), 1)
        self.assertEqual(result.accepted[0].invoice_date, date(2026, 3, 1))

    def test_duplicates_are_detected_across_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = write_jsonl(tmp, "a.jsonl", [json.dumps(GOOD)])
            b = write_jsonl(tmp, "b.jsonl", [json.dumps(GOOD)])
            result = ingest_paths([a, b])
        self.assertEqual(len(result.accepted), 1)
        self.assertEqual(result.quarantined[0].reason_codes, [R.DUPLICATE_ID])

    def test_unsupported_extension_raises(self):
        with self.assertRaises(ValueError):
            ingest_paths(["data.parquet"])


class OutputTests(unittest.TestCase):
    def test_write_outputs_creates_inspectable_artifacts(self):
        result = ingest_paths([ROOT / "data/malformed/invoices_malformed.csv"])
        with tempfile.TemporaryDirectory() as tmp:
            summary = write_outputs(result, tmp)
            names = {p.name for p in Path(tmp).iterdir()}
            report = (Path(tmp) / "ingest_report.md").read_text()
        self.assertEqual(names, {"accepted.jsonl", "quarantine.jsonl", "ingest_report.json", "ingest_report.md"})
        self.assertEqual(summary["accepted"] + summary["quarantined"], summary["total_rows"])
        self.assertIn("Quarantine reasons", report)


if __name__ == "__main__":
    unittest.main()
