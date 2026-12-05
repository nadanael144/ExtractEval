"""The extraction prompt. Changing it changes the hash, which invalidates fixtures on purpose."""
from __future__ import annotations

import hashlib

PROMPT_VERSION = "v1"

_TEMPLATE = """You extract invoice data. Read the document and return ONE JSON object with exactly these keys:
invoice_id, vendor_name, invoice_date (YYYY-MM-DD), due_date (YYYY-MM-DD), currency (USD, EUR, GBP or EGP), subtotal, tax_amount, total (numbers, no currency symbols).
Rules: use only information in the document; do not guess missing values; output JSON only.

<document>
__DOCUMENT__
</document>"""


def build_prompt(document: str) -> str:
    return _TEMPLATE.replace("__DOCUMENT__", document.strip("\n"))


def prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()
