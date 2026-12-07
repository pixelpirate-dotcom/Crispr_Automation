"""Reads the lab's shared Google Sheet to suggest the next free SOP project
code (PHYX-<EmployeeEmailName>-<Sequence>-<Year>) — the "Employeess Email"
tab (one column of employee emails; the code uses the part before "@") and
the "Project Codes" tab (every code issued so far).

Read-only: the whole workbook is fetched via its public xlsx export, which
works with no Google API credentials as long as the sheet is link-shared
("Anyone with the link can view") — verified live against the real sheet.
Writing a new row back (auto-logging each issued code) needs real
service-account write access and isn't wired up yet.

SHEET_ID is the real master sheet (swapped in from the earlier test copy).
"""
import io
import re
from datetime import datetime
from typing import Optional

import requests
from openpyxl import load_workbook

SHEET_ID = "10sEk9VlxiqrMhiUAPAL_ku_EV4KV2-C7"
EXPORT_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=xlsx"

_EMPLOYEE_SHEET_NAME = "Employeess Email (Added by Aman"  # Google's xlsx export truncates tab names over 31 chars — no closing paren
_CODES_SHEET_NAME = "Project Codes (Added by Aman)"
_CODE_RE = re.compile(r"^PHYX-([A-Za-z0-9_.+-]+)-(\d+)-(\d{4})$", re.IGNORECASE)


def _fetch_workbook():
    r = requests.get(EXPORT_URL, timeout=20)
    r.raise_for_status()
    return load_workbook(io.BytesIO(r.content), read_only=True, data_only=True)


def _local_part(email) -> Optional[str]:
    email = str(email).strip() if email else ""
    if "@" not in email:
        return None
    return email.split("@", 1)[0].strip().lower()


def list_employees() -> list:
    """Returns one entry per registered email, `name` and `employee_id` both
    set to the email's local part (e.g. "aniketaman" for
    aniketaman@phyx44.com) — that's what Step 1.1 matches against and what
    goes into the project code, since this sheet has no separate name/ID
    columns, only emails.
    """
    wb = _fetch_workbook()
    if _EMPLOYEE_SHEET_NAME not in wb.sheetnames:
        raise ValueError(f"Sheet tab '{_EMPLOYEE_SHEET_NAME}' not found")
    ws = wb[_EMPLOYEE_SHEET_NAME]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []

    employees = []
    seen = set()
    for row in rows[1:]:  # skip header row
        if not row:
            continue
        local = _local_part(row[0])
        if not local or local in seen:
            continue
        seen.add(local)
        employees.append({"name": local, "employee_id": local})
    return employees


def suggest_next_code(employee_id: str, year: Optional[int] = None) -> dict:
    employee_id = employee_id.strip().lower()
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
            code_emp_id, code_seq, code_year = m.group(1).lower(), int(m.group(2)), int(m.group(3))
            if code_emp_id == employee_id and code_year == year:
                max_seq = max(max_seq, code_seq)

    next_seq = max_seq + 1
    return {
        "suggested_code": f"PHYX-{employee_id}-{next_seq:03d}-{year}",
        "employee_id": employee_id,
        "sequence": next_seq,
        "year": year,
    }


def code_exists(code: str) -> bool:
    """Checks whether an exact project code string is already present
    anywhere in the Project Codes sheet — since writing back isn't wired up
    (see module docstring), the user has to add their own code to the
    sheet by hand; this is the actual verification behind Step 1's "I've
    added this project code to the sheet" checkbox, instead of just
    trusting the checkbox on its own.
    """
    code = code.strip().lower()
    if not code:
        return False
    wb = _fetch_workbook()
    if _CODES_SHEET_NAME not in wb.sheetnames:
        raise ValueError(f"Sheet tab '{_CODES_SHEET_NAME}' not found")
    ws = wb[_CODES_SHEET_NAME]
    for row in ws.iter_rows(values_only=True):
        for cell in row:
            if cell and str(cell).strip().lower() == code:
                return True
    return False
