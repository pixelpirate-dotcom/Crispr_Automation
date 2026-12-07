from typing import List

import requests
from fastapi import APIRouter, HTTPException

from ..schemas import SopCodeEmployeeOut, SopCodeSuggestionOut, SopCodeVerifyOut
from ..services import sop_code_registry_service

router = APIRouter(prefix="/api/sop-codes", tags=["sop-codes"])


def _wrap(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except requests.RequestException as e:
        raise HTTPException(502, f"Could not reach the Google Sheet: {e}")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/employees", response_model=List[SopCodeEmployeeOut])
def employees():
    return _wrap(sop_code_registry_service.list_employees)


@router.get("/suggest", response_model=SopCodeSuggestionOut)
def suggest(employee_id: str):
    return _wrap(sop_code_registry_service.suggest_next_code, employee_id)


@router.get("/verify", response_model=SopCodeVerifyOut)
def verify(code: str):
    return {"exists": _wrap(sop_code_registry_service.code_exists, code)}
