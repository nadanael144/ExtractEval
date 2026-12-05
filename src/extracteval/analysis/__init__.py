"""Failure analysis and reporting (Milestone 4): statistics, label agreement, results.json, report."""
from .labels import (
    LabelError, Labeler, build_label_sheet, cohen_kappa, compare, load_labels, select_label_sample,
)
from .report import render_report
from .results import (
    ResultsError, build_results, build_results_from_files, load_eval_dir, run_info_from_manifest, write_results,
)

__all__ = [
    "LabelError", "Labeler", "build_label_sheet", "cohen_kappa", "compare", "load_labels",
    "select_label_sample", "render_report", "ResultsError", "build_results", "build_results_from_files",
    "load_eval_dir", "run_info_from_manifest", "write_results",
]
