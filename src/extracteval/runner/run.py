"""Run a provider over source documents; record fixtures; write inspectable run outputs."""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .parsing import parse_response
from .prompt import PROMPT_VERSION, build_prompt, prompt_hash
from .providers import Provider, ProviderError


@dataclass
class RunItem:
    record_id: str
    source_text: str


@dataclass
class RunResult:
    record_id: str
    prompt_hash: str
    response: str | None = None
    error: str | None = None
    parsed: dict | None = None
    parse_error: str | None = None
    format_quirks: list[str] = field(default_factory=list)
    meta: dict | None = None  # answer key from simulated runs; kept OUT of run outputs

    def to_output_dict(self) -> dict:
        return {
            "record_id": self.record_id, "prompt_hash": self.prompt_hash, "response": self.response,
            "error": self.error, "parsed": self.parsed, "parse_error": self.parse_error,
            "format_quirks": self.format_quirks,
        }


def load_sources(path) -> list[RunItem]:
    items = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                row = json.loads(line)
                items.append(RunItem(row["record_id"], row["source_text"]))
    return items


def run_extraction(provider: Provider, items: list[RunItem],
                   prompt_builder: Callable[[str], str] = build_prompt) -> list[RunResult]:
    """Provider failures are recorded per item; other exceptions are bugs and propagate."""
    results = []
    for item in items:
        prompt = prompt_builder(item.source_text)
        result = RunResult(item.record_id, prompt_hash(prompt))
        try:
            result.response = provider.complete(prompt)
        except ProviderError as exc:
            result.error = str(exc)
            results.append(result)
            continue
        result.meta = getattr(provider, "last_meta", None)
        parsed = parse_response(result.response)
        result.parsed, result.format_quirks = parsed.data, parsed.quirks
        result.parse_error = parsed.issue.message if parsed.issue else None
        results.append(result)
    return results


def save_fixtures(path, results: list[RunResult], provider: Provider) -> int:
    lines = []
    for r in results:
        if r.response is None:
            continue
        lines.append(json.dumps({
            "prompt_hash": r.prompt_hash, "record_id": r.record_id, "provider": provider.name,
            "model": provider.model, "prompt_version": PROMPT_VERSION, "response": r.response,
            "meta": r.meta,
        }, sort_keys=True) + "\n")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("".join(lines), encoding="utf-8")
    return len(lines)


def summarize_run(results: list[RunResult], provider: Provider, sources_path) -> dict:
    quirks = Counter(q for r in results for q in r.format_quirks)
    return {
        "provider": provider.name, "model": provider.model, "prompt_version": PROMPT_VERSION,
        "sources": str(sources_path), "total": len(results),
        "responded": sum(r.response is not None for r in results),
        "provider_errors": sum(r.error is not None for r in results),
        "parse_failures": sum(r.parse_error is not None for r in results),
        "parsed_ok": sum(r.parsed is not None for r in results),
        "format_quirks": dict(sorted(quirks.items())),
    }


def render_run_report(results: list[RunResult], summary: dict) -> str:
    s = summary
    lines = [
        "# Run report", "",
        f"- Provider: `{s['provider']}` / `{s['model']}`  (prompt {s['prompt_version']})",
        f"- Documents: **{s['total']}**; responded: **{s['responded']}**; parsed to JSON: **{s['parsed_ok']}**",
        f"- Provider errors: **{s['provider_errors']}**; parse failures: **{s['parse_failures']}**", "",
    ]
    if s["provider"] == "simulated" or "simulated" in s["model"]:
        lines += ["> Responses come from a rule-based simulator with injected faults, not a real LLM.", ""]
    if s["format_quirks"]:
        lines += ["## Format quirks (tolerated, still reportable)", "", "| Quirk | Count |", "|---|---|"]
        lines += [f"| `{q}` | {n} |" for q, n in s["format_quirks"].items()] + [""]
    problems = [r for r in results if r.error or r.parse_error]
    if problems:
        lines += ["## Items needing attention", "", "| Record | Problem |", "|---|---|"]
        lines += [f"| {r.record_id} | {r.error or r.parse_error} |" for r in problems]
    else:
        lines.append("All items produced parseable output.")
    return "\n".join(lines) + "\n"


def write_run(out_dir, results: list[RunResult], summary: dict) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "responses.jsonl").write_text(
        "".join(json.dumps(r.to_output_dict(), sort_keys=True) + "\n" for r in results), encoding="utf-8")
    (out / "run_manifest.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "run_report.md").write_text(render_run_report(results, summary), encoding="utf-8")
