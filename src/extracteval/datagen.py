"""Deterministic sample data: a clean gold set and a malformed set with expected outcomes."""
from __future__ import annotations

import csv
import io
import json
import random
from datetime import date, timedelta
from pathlib import Path

from . import reasons as R

FIELDS = ["invoice_id", "vendor_name", "invoice_date", "due_date",
          "currency", "subtotal", "tax_amount", "total"]
VENDORS = ["Nile Supplies Co", "Delta Office Systems", "Harbor Logistics", "Pharos Tech Services",
           "Cairo Print House", "Bluewave Components", "Sahara Packaging", "Alexandria Metalworks"]
CURRENCIES = ["USD", "EUR", "GBP", "EGP"]
TAX_RATES = [0.0, 0.05, 0.14, 0.20]
_LATIN1_PLACEHOLDER = "@@LATIN1_CAFE@@"


def generate_clean(n: int = 20, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        inv = date(2026, 1, 1) + timedelta(days=rng.randint(0, 330))
        due = inv + timedelta(days=rng.choice([15, 30, 45, 60]))
        sub = round(rng.uniform(50, 5000), 2)
        tax = round(sub * rng.choice(TAX_RATES), 2)
        rows.append({
            "invoice_id": f"INV-{100001 + i}",
            "vendor_name": rng.choice(VENDORS),
            "invoice_date": inv.isoformat(),
            "due_date": due.isoformat(),
            "currency": rng.choice(CURRENCIES),
            "subtotal": sub, "tax_amount": tax, "total": round(sub + tax, 2),
        })
    return rows


def _stringify(row: dict) -> dict:
    return {k: (f"{v:.2f}" if isinstance(v, float) else str(v)) for k, v in row.items()}


def _csv_line(values) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow(values)
    return buf.getvalue()


def write_csv(rows: list[dict], path: Path) -> None:
    text = _csv_line(FIELDS) + "".join(_csv_line([_stringify(r)[f] for f in FIELDS]) for r in rows)
    path.write_bytes(text.encode("utf-8"))


def write_jsonl(rows: list[dict], path: Path) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def build_malformed(pool: list[dict]) -> tuple[bytes, dict]:
    """6 good rows plus 11 seeded bad rows. Returns (csv bytes, expected outcomes)."""
    t = [_stringify(r) for r in pool]
    good = t[:6]
    inv10 = date.fromisoformat(t[10]["invoice_date"])
    cases = [
        ("missing_vendor",      {**t[6], "vendor_name": ""},                 [R.MISSING_FIELD]),
        ("wrong_type_total",    {**t[7], "total": "abc"},                    [R.WRONG_TYPE]),
        ("impossible_date",     {**t[8], "invoice_date": "2026-13-45"},      [R.INVALID_FORMAT]),
        ("duplicate_id",        dict(good[0]),                               [R.DUPLICATE_ID]),
        ("total_mismatch",      {**t[9], "total": f"{float(t[9]['total']) + 10:.2f}"},
                                                                             [R.BUSINESS_RULE_TOTAL_MISMATCH]),
        ("due_before_invoice",  {**t[10], "due_date": (inv10 - timedelta(days=5)).isoformat()},
                                                                             [R.BUSINESS_RULE_DATE_ORDER]),
        ("unknown_currency",    {**t[11], "currency": "XYZ"},                [R.ENUM_VIOLATION]),
        ("negative_amount",     {**t[12], "subtotal": "-50.00", "tax_amount": "0.00", "total": "-50.00"},
                                                                             [R.OUT_OF_RANGE]),
        ("bad_invoice_id",      {**t[13], "invoice_id": "INV-12"},           [R.INVALID_FORMAT]),
        ("encoding_corruption", {**t[14], "vendor_name": _LATIN1_PLACEHOLDER}, [R.ENCODING_ERROR]),
        ("truncated_row",       "INV-100099,Nile Supplies Co,2026-03-01",    [R.MALFORMED_ROW]),
    ]
    ordered = [("good", g, []) for g in good[:2]] + cases + [("good", g, []) for g in good[2:]]

    lines, expected_rows, accepted_lines = [_csv_line(FIELDS)], {}, []
    for idx, (name, row, codes) in enumerate(ordered):
        line_no = idx + 2  # header is line 1
        lines.append(row + "\n" if isinstance(row, str) else _csv_line([row[f] for f in FIELDS]))
        if codes:
            expected_rows[str(line_no)] = {"case": name, "expected_codes": sorted(codes)}
        else:
            accepted_lines.append(line_no)

    data = "".join(lines).encode("utf-8").replace(_LATIN1_PLACEHOLDER.encode(), b"Caf\xe9 Nile")
    expected = {"file": "invoices_malformed.csv", "rows": expected_rows, "accepted_lines": accepted_lines}
    return data, expected


_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _long_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{int(d)} {_MONTHS[int(m) - 1]} {y}"


def render_source(rec: dict, template: str) -> str:
    """Render a gold record as document text. Layout A: labelled lines. Layout B: prose."""
    if template == "A":
        return (
            "INVOICE\n"
            f"Invoice No: {rec['invoice_id']}\nVendor: {rec['vendor_name']}\n"
            f"Date: {rec['invoice_date']}\nDue Date: {rec['due_date']}\nCurrency: {rec['currency']}\n"
            f"Subtotal: {rec['subtotal']:.2f}\nTax: {rec['tax_amount']:.2f}\nTotal Due: {rec['total']:.2f}"
        )
    return (
        f"From: {rec['vendor_name']}\n"
        f"Ref {rec['invoice_id']} issued on {_long_date(rec['invoice_date'])}, "
        f"payment due by {_long_date(rec['due_date'])}.\n"
        f"Amounts in {rec['currency']} -- net {rec['subtotal']:.2f}, VAT {rec['tax_amount']:.2f}, "
        f"grand total {rec['total']:.2f}."
    )


def write_sources(rows: list[dict], path: Path) -> None:
    lines = []
    for i, rec in enumerate(rows):
        template = "AB"[i % 2]
        lines.append(json.dumps({"record_id": rec["invoice_id"], "template": template,
                                 "source_text": render_source(rec, template), "gold": rec}) + "\n")
    path.write_text("".join(lines), encoding="utf-8")


def generate_all(out_dir, seed: int = 7) -> dict[str, Path]:
    out = Path(out_dir)
    (out / "gold").mkdir(parents=True, exist_ok=True)
    (out / "malformed").mkdir(parents=True, exist_ok=True)
    pool = generate_clean(20, seed)
    paths = {
        "clean_csv": out / "gold" / "invoices_clean.csv",
        "clean_jsonl": out / "gold" / "invoices_clean.jsonl",
        "source_jsonl": out / "gold" / "invoices_source.jsonl",
        "malformed_csv": out / "malformed" / "invoices_malformed.csv",
        "expected": out / "malformed" / "expected.json",
    }
    write_csv(pool, paths["clean_csv"])
    write_jsonl(pool, paths["clean_jsonl"])
    write_sources(pool, paths["source_jsonl"])
    data, expected = build_malformed(pool)
    paths["malformed_csv"].write_bytes(data)
    paths["expected"].write_text(json.dumps(expected, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return paths
