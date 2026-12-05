"""Typed view of a record that has passed validation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class InvoiceRecord:
    invoice_id: str
    vendor_name: str
    invoice_date: date
    due_date: date
    currency: str
    subtotal: float
    tax_amount: float
    total: float

    @classmethod
    def from_dict(cls, data: dict) -> "InvoiceRecord":
        """Build from a dict that already passed validate_record()."""
        return cls(
            invoice_id=data["invoice_id"],
            vendor_name=data["vendor_name"],
            invoice_date=date.fromisoformat(data["invoice_date"]),
            due_date=date.fromisoformat(data["due_date"]),
            currency=data["currency"],
            subtotal=float(data["subtotal"]),
            tax_amount=float(data["tax_amount"]),
            total=float(data["total"]),
        )

    def to_dict(self) -> dict:
        return {
            "invoice_id": self.invoice_id,
            "vendor_name": self.vendor_name,
            "invoice_date": self.invoice_date.isoformat(),
            "due_date": self.due_date.isoformat(),
            "currency": self.currency,
            "subtotal": self.subtotal,
            "tax_amount": self.tax_amount,
            "total": self.total,
        }
