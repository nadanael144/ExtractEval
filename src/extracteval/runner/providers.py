"""Model providers behind one tiny interface: complete(prompt) -> text.

- ReplayProvider:    serves recorded responses by prompt hash (offline, deterministic).
- SimulatedProvider: rule-based extractor that injects known faults (NOT a real LLM).
- AnthropicProvider: live API call over urllib, opt-in, no third-party dependency.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import date, timedelta
from typing import Callable, Protocol

from .prompt import prompt_hash


class ProviderError(Exception):
    """A provider could not produce a response (recorded per item, never fatal)."""


class FixtureMissError(ProviderError):
    """No recorded response for this prompt (fixtures are stale or incomplete)."""


class Provider(Protocol):
    name: str
    model: str

    def complete(self, prompt: str) -> str: ...


class ReplayProvider:
    name = "replay"

    def __init__(self, fixtures_path):
        self._by_hash: dict[str, dict] = {}
        with open(fixtures_path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    entry = json.loads(line)
                    self._by_hash[entry["prompt_hash"]] = entry
        first = next(iter(self._by_hash.values()), {})
        self.recorded_with = f"{first.get('provider', '?')}/{first.get('model', '?')}"
        self.model = f"replay of {self.recorded_with}"

    def complete(self, prompt: str) -> str:
        key = prompt_hash(prompt)
        if key not in self._by_hash:
            raise FixtureMissError(f"no fixture for prompt hash {key[:12]}; re-record after changing the prompt")
        return self._by_hash[key]["response"]


# ---------------------------------------------------------------- simulated

FAULT_PLAN = [
    "none", "hallucinated_vendor", "none", "wrong_total_amount", "none", "date_format_swap",
    "none", "missing_field", "none", "markdown_fenced", "none", "implausible_due_date",
    "none", "prose_wrapped", "none", "truncated_json", "none", "total_as_string", "none", "none",
]
FAULT_KINDS = sorted(set(FAULT_PLAN) - {"none"})
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _iso(day: str, mon: str, year: str) -> str:
    return date(int(year), _MONTHS.index(mon) + 1, int(day)).isoformat()


def _extract(doc: str) -> dict | None:
    """Read the two synthetic invoice layouts (A: labelled lines, B: prose)."""
    try:
        a_id = re.search(r"^Invoice No:\s*(INV-\d+)\s*$", doc, re.M)
        if a_id:
            def field(label):
                return re.search(rf"^{label}:\s*(.+?)\s*$", doc, re.M).group(1)
            return {
                "invoice_id": a_id.group(1), "vendor_name": field("Vendor"),
                "invoice_date": field("Date"), "due_date": field("Due Date"),
                "currency": field("Currency"), "subtotal": float(field("Subtotal")),
                "tax_amount": float(field("Tax")), "total": float(field("Total Due")),
            }
        vendor = re.search(r"^From:\s*(.+?)\s*$", doc, re.M).group(1)
        ref = re.search(r"Ref\s+(INV-\d+)\s+issued on\s+(\d{1,2}) (\w{3}) (\d{4}), "
                        r"payment due by\s+(\d{1,2}) (\w{3}) (\d{4})", doc)
        amt = re.search(r"Amounts in (\w{3}) -- net (\d+\.\d{2}), VAT (\d+\.\d{2}), grand total (\d+\.\d{2})", doc)
        return {
            "invoice_id": ref.group(1), "vendor_name": vendor,
            "invoice_date": _iso(*ref.group(2, 3, 4)), "due_date": _iso(*ref.group(5, 6, 7)),
            "currency": amt.group(1), "subtotal": float(amt.group(2)),
            "tax_amount": float(amt.group(3)), "total": float(amt.group(4)),
        }
    except (AttributeError, ValueError):
        return None


class SimulatedProvider:
    """Deterministic stand-in for a model. Faults are known, so evaluators can be tested
    against an answer key. Responses are labelled simulated everywhere; never present
    them as real model output."""

    name = "simulated"
    model = "simulated-extractor-v1"

    def __init__(self, seed: int = 7):
        self.seed = seed
        self.last_meta: dict | None = None

    def complete(self, prompt: str) -> str:
        doc = re.search(r"<document>\n(.*?)\n</document>", prompt, re.S)
        rec = _extract(doc.group(1)) if doc else None
        if rec is None:
            self.last_meta = {"injected_fault": "unreadable_document"}
            return "I could not find invoice data in this document."
        # Consecutive invoice numbers walk the plan in order, so any 20 consecutive
        # documents hit every plan slot exactly once (guaranteed fault coverage).
        number = int(rec["invoice_id"].split("-")[1])
        fault = FAULT_PLAN[(number + self.seed) % len(FAULT_PLAN)]
        self.last_meta = {"injected_fault": fault}
        return self._render(rec, fault)

    @staticmethod
    def _render(rec: dict, fault: str) -> str:
        body = dict(rec)
        if fault == "hallucinated_vendor":
            body["vendor_name"] += " International Ltd"
        elif fault == "wrong_total_amount":
            body["total"] = round(body["total"] + 87.5, 2)
        elif fault == "date_format_swap":
            for key in ("invoice_date", "due_date"):
                y, m, d = body[key].split("-")
                body[key] = f"{d}/{m}/{y}"
        elif fault == "missing_field":
            body.pop("tax_amount")
        elif fault == "implausible_due_date":
            body["due_date"] = (date.fromisoformat(body["invoice_date"]) + timedelta(days=400)).isoformat()
        elif fault == "total_as_string":
            body["total"] = f"{body['total']:,.2f}"
        text = json.dumps(body, indent=2)
        if fault == "markdown_fenced":
            return f"```json\n{text}\n```"
        if fault == "prose_wrapped":
            return f"Here is the extracted invoice:\n\n{text}\n\nLet me know if you need anything else."
        if fault == "truncated_json":
            return text[: int(len(text) * 0.6)]
        return text


# ---------------------------------------------------------------- live

API_URL = "https://api.anthropic.com/v1/messages"
HttpPost = Callable[[str, dict, bytes], "tuple[int, str]"]


def _urllib_post(url: str, headers: dict, body: bytes) -> tuple[int, str]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=60) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        raise ProviderError(f"network error: {exc.reason}") from exc


class AnthropicProvider:
    """Opt-in live provider. The model id is required (no default), so it never goes stale."""

    name = "anthropic"

    def __init__(self, model: str, api_key: str | None = None, http_post: HttpPost | None = None,
                 max_tokens: int = 1024):
        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ProviderError("ANTHROPIC_API_KEY is not set")
        self.model, self._key, self._max_tokens = model, key, max_tokens
        self._post = http_post or _urllib_post

    def complete(self, prompt: str) -> str:
        body = json.dumps({
            "model": self.model, "max_tokens": self._max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        headers = {"x-api-key": self._key, "anthropic-version": "2023-06-01",
                   "content-type": "application/json"}
        status, payload = self._post(API_URL, headers, body)
        if status != 200:
            raise ProviderError(f"HTTP {status}: {payload[:200]}")
        try:
            blocks = json.loads(payload).get("content", [])
        except json.JSONDecodeError as exc:
            raise ProviderError("response was not valid JSON") from exc
        texts = [b.get("text", "") for b in blocks if b.get("type") == "text"]
        if not texts:
            raise ProviderError("response had no text content")
        return "".join(texts)
