"""Locate and load the files in contracts/ (the single source of truth)."""
from __future__ import annotations

import json
import os
from pathlib import Path

# Works from a source checkout or an editable install (pip install -e .).
ROOT = Path(os.environ.get("EXTRACTEVAL_ROOT", Path(__file__).resolve().parents[2]))
CONTRACTS_DIR = ROOT / "contracts"


def _load(filename: str) -> dict:
    with open(CONTRACTS_DIR / filename, encoding="utf-8") as fh:
        return json.load(fh)


def load_schema(name: str) -> dict:
    """load_schema('record') reads contracts/record.schema.json."""
    return _load(f"{name}.schema.json")


def load_taxonomy() -> dict:
    return _load("taxonomy.json")
