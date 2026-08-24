"""Reads the lab's shared Google Sheet's per-site primer logs ("Hyderabad",
"Bangalore" tabs — each row an already-ordered/used primer: Primer, Sequence,
Direction, Target, Supplier, Length of bases) so Step 6's "Add Primer" can
pick an existing lab primer instead of retyping its sequence by hand.

Read-only, same public xlsx export as sop_code_registry_service.py — works
with no Google API credentials as long as the sheet stays link-shared. The
combined tabs run to ~3000 rows, so the parsed list is cached in memory for
a few minutes instead of re-fetching the whole workbook on every keystroke.
"""
import io
import time
from typing import Optional

import requests
from openpyxl import load_workbook

SHEET_ID = "1MNADxzdktAI9RcAtIe7_vAnxbsfQeHYFSTnHq1WjV1s"
EXPORT_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=xlsx"
PRIMER_SHEET_NAMES = ["Hyderabad", "Bangalore"]

_CACHE_TTL_SECONDS = 300
_cache = {"primers": None, "fetched_at": 0.0}

# Both tabs share the same real column order (Primer, Sequence, Direction,
# Target, Supplier, ...) but not every tab labels every column — e.g.
# "Bangalore"'s Primer column header is blank and its Supplier column is
# headed "ga" instead. Fall back to position when a header name is missing,
# same swap/mislabel tolerance already used for the EmployeeID-Codes tab.
_COLUMN_POSITION_FALLBACK = {"primer": 0, "sequence": 1, "direction": 2, "target": 3, "supplier": 4}


def _fetch_workbook():
    r = requests.get(EXPORT_URL, timeout=30)
    r.raise_for_status()
    return load_workbook(io.BytesIO(r.content), read_only=True, data_only=True)


def _cell(row, idx) -> Optional[str]:
    if idx is None or idx >= len(row) or row[idx] is None:
        return None
    return str(row[idx]).strip() or None


def _load_primers() -> list:
    wb = _fetch_workbook()
    primers = []
    for sheet_name in PRIMER_SHEET_NAMES:
        if sheet_name not in wb.sheetnames:
            continue
        ws = wb[sheet_name]
        rows = ws.iter_rows(values_only=True)
        header = [str(h).strip().lower() if h is not None else "" for h in (next(rows, None) or [])]

        def col(key):
            return header.index(key) if key in header else _COLUMN_POSITION_FALLBACK.get(key)

        name_idx, seq_idx = col("primer"), col("sequence")
        direction_idx, target_idx, supplier_idx = col("direction"), col("target"), col("supplier")
        if name_idx is None or seq_idx is None:
            continue

        for row in rows:
            name, sequence = _cell(row, name_idx), _cell(row, seq_idx)
            if not name or not sequence:
                continue
            primers.append({
                "name": name,
                "sequence": sequence.upper(),
                "direction": _cell(row, direction_idx),
                "target": _cell(row, target_idx),
                "supplier": _cell(row, supplier_idx),
                "site": sheet_name,
            })
    return primers


def list_primers(force_refresh: bool = False) -> list:
    now = time.time()
    stale = (now - _cache["fetched_at"]) > _CACHE_TTL_SECONDS
    if force_refresh or _cache["primers"] is None or stale:
        _cache["primers"] = _load_primers()
        _cache["fetched_at"] = now
    return _cache["primers"]


def search_primers(query: str, limit: int = 25) -> list:
    query = (query or "").strip().lower()
    primers = list_primers()
    if not query:
        return primers[:limit]
    matches = [
        p for p in primers
        if query in p["name"].lower() or (p["target"] and query in p["target"].lower())
    ]
    return matches[:limit]
