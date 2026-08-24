"""Reads the lab's shared Google Sheet to suggest the next free SOP project
code (PHYX-<EmployeeID>-<Sequence>-<Year>) — the "EmployeeID-Codes" tab
(name -> a permanent 2-digit employee ID, avoiding initials collisions
across ~30 people) and the "Sop codes -app" tab (every code issued so far).

Read-only: the whole workbook is fetched via its public xlsx export, which
works with no Google API credentials as long as the sheet is link-shared
("Anyone with the link can view") — verified live against the real sheet.
Writing a new row back (auto-logging each issued code) needs real
service-account write access and isn't wired up yet.
"""
import io
import re
from datetime import datetime
from typing import Optional

import requests
from openpyxl import load_workbook

SHEET_ID = "1MNADxzdktAI9RcAtIe7_vAnxbsfQeHYFSTnHq1WjV1s"
EXPORT_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=xlsx"

_EMPLOYEE_SHEET_NAME = "EmployeeID-Codes"
_CODES_SHEET_NAME = "Sop codes -app"
_CODE_RE = re.compile(r"^PHYX-(\d+)-(\d+)-(\d{4})$", re.IGNORECASE)


def _fetch_workbook():
    r = requests.get(EXPORT_URL, timeout=20)
    r.raise_for_status()
    return load_workbook(io.BytesIO(r.content), read_only=True, data_only=True)


def _normalize_employee_id(raw) -> Optional[str]:
    # Google Sheets often stores a plain "1" as the float 1.0 — normalize
    # either shape to a permanent, zero-padded 2-digit code.
    try:
        return f"{int(float(raw)):02d}"
    except (TypeError, ValueError):
        return None


def list_employees() -> list:
    wb = _fetch_workbook()
    if _EMPLOYEE_SHEET_NAME not in wb.sheetnames:
        raise ValueError(f"Sheet tab '{_EMPLOYEE_SHEET_NAME}' not found")
    ws = wb[_EMPLOYEE_SHEET_NAME]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []

    header = [str(h).strip().lower() if h is not None else "" for h in rows[0]]
    try:
        name_idx = header.index("employee")
        id_idx = header.index("id")
    except ValueError:
        raise ValueError("Expected 'Employee' and 'ID' columns in the EmployeeID-Codes tab")

    employees = []
    for row in rows[1:]:
        if name_idx >= len(row) or id_idx >= len(row):
            continue
        # Which column actually holds the name vs the ID is determined by
        # content, not just header position — this sheet has them swapped
        # relative to their own header labels for at least one real row.
        val_under_employee_header, val_under_id_header = row[name_idx], row[id_idx]
        id_from_id_col = _normalize_employee_id(val_under_id_header)
        id_from_employee_col = _normalize_employee_id(val_under_employee_header)
        if id_from_id_col is not None and id_from_employee_col is None:
            name, employee_id = val_under_employee_header, id_from_id_col
        elif id_from_employee_col is not None and id_from_id_col is None:
            name, employee_id = val_under_id_header, id_from_employee_col
        else:
            continue  # ambiguous (both or neither column is numeric) — skip
        if not name:
            continue
        employees.append({"name": str(name).strip(), "employee_id": employee_id})
    return employees


def suggest_next_code(employee_id: str, year: Optional[int] = None) -> dict:
    employee_id = employee_id.strip().zfill(2)
    year = year or datetime.now().year

    wb = _fetch_workbook()
    if _CODES_SHEET_NAME not in wb.sheetnames:
        raise ValueError(f"Sheet tab '{_CODES_SHEET_NAME}' not found")
    ws = wb[_CODES_SHEET_NAME]

    max_seq = 0
    for row in ws.iter_rows(values_only=True):
        for cell in row:
            if not cell:
                continue
            m = _CODE_RE.match(str(cell).strip())
            if not m:
                continue
            code_emp_id, code_seq, code_year = m.group(1).zfill(2), int(m.group(2)), int(m.group(3))
            if code_emp_id == employee_id and code_year == year:
                max_seq = max(max_seq, code_seq)

    next_seq = max_seq + 1
    return {
        "suggested_code": f"PHYX-{employee_id}-{next_seq:03d}-{year}",
        "employee_id": employee_id,
        "sequence": next_seq,
        "year": year,
    }
