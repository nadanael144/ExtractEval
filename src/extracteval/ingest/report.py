"""Write inspectable ingestion artifacts: accepted, quarantine, and a report."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .pipeline import IngestResult


def summarize(result: IngestResult) -> dict:
    by_code = Counter(code for q in result.quarantined for code in q.reason_codes)
    return {
        "sources": result.sources,
        "total_rows": result.total_rows,
        "accepted": len(result.accepted),
        "quarantined": len(result.quarantined),
        "quarantine_rate": round(result.quarantine_rate, 4),
        "reason_code_counts": dict(sorted(by_code.items())),
    }


def render_markdown(result: IngestResult, summary: dict) -> str:
    lines = [
        "# Ingestion report", "",
        f"- Sources: {', '.join(f'`{s}`' for s in summary['sources'])}",
        f"- Rows read: **{summary['total_rows']}**",
        f"- Accepted: **{summary['accepted']}**",
        f"- Quarantined: **{summary['quarantined']}** ({summary['quarantine_rate']:.1%})",
        "",
    ]
    if summary["reason_code_counts"]:
        lines += ["## Quarantine reasons", "", "| Reason code | Rows |", "|---|---|"]
        lines += [f"| `{c}` | {n} |" for c, n in summary["reason_code_counts"].items()]
        lines += ["", "## Quarantined rows", "", "| Source line | Codes | First issue |", "|---|---|---|"]
        for q in result.quarantined:
            src = f"{Path(q.source).name}:{q.line}"
            lines.append(f"| {src} | {', '.join(q.reason_codes)} | {q.issues[0].field}: {q.issues[0].message} |")
    else:
        lines.append("No rows were quarantined.")
    return "\n".join(lines) + "\n"


def write_outputs(result: IngestResult, out_dir) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize(result)
    (out / "accepted.jsonl").write_text(
        "".join(json.dumps(r.to_dict()) + "\n" for r in result.accepted), encoding="utf-8")
    (out / "quarantine.jsonl").write_text(
        "".join(json.dumps(q.to_dict(), ensure_ascii=False) + "\n" for q in result.quarantined), encoding="utf-8")
    (out / "ingest_report.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (out / "ingest_report.md").write_text(render_markdown(result, summary), encoding="utf-8")
    return summary
