"""Shared helpers for evaluator tests (not a test module)."""
import json
from pathlib import Path

from extracteval.evaluators import EvalInput, evaluate_record
from extracteval.runner import ReplayProvider, load_sources, run_extraction

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "data/gold/invoices_source.jsonl"
FIXTURES = ROOT / "data/fixtures/simulated_v1.jsonl"

GOOD = {
    "invoice_id": "INV-100001", "vendor_name": "Nile Supplies Co",
    "invoice_date": "2026-03-01", "due_date": "2026-03-31", "currency": "USD",
    "subtotal": 100.0, "tax_amount": 14.0, "total": 114.0,
}
GOOD_SOURCE = (
    "INVOICE\nInvoice No: INV-100001\nVendor: Nile Supplies Co\nDate: 2026-03-01\n"
    "Due Date: 2026-03-31\nCurrency: USD\nSubtotal: 100.00\nTax: 14.00\nTotal Due: 114.00"
)


def source_rows():
    return {json.loads(l)["record_id"]: json.loads(l) for l in SOURCES.read_text().splitlines() if l.strip()}


def answer_key():
    """record_id -> injected fault, read from fixture meta (evaluators never see it)."""
    return {json.loads(l)["record_id"]: json.loads(l)["meta"]["injected_fault"]
            for l in FIXTURES.read_text().splitlines() if l.strip()}


def replay_inputs():
    """Replay the committed simulated fixtures into EvalInputs (prompt hashes must still match)."""
    sources = source_rows()
    results = run_extraction(ReplayProvider(FIXTURES), load_sources(SOURCES))
    return [EvalInput.from_run_row(r.to_output_dict(), sources[r.record_id]) for r in results]


def fixture_evaluations():
    return {inp.record_id: evaluate_record(inp) for inp in replay_inputs()}


def make_input(parsed=None, source=GOOD_SOURCE, gold=None, **kw):
    return EvalInput(record_id="INV-100001", source_text=source, parsed=parsed, gold=gold, **kw)


def with_fields(**changes):
    rec = dict(GOOD)
    for key, value in changes.items():
        if value is _DROP:
            rec.pop(key)
        else:
            rec[key] = value
    return rec


_DROP = object()
DROP = _DROP
