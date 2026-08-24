from typing import List

import requests
from fastapi import APIRouter, HTTPException

from ..schemas import PrimerRegistryEntryOut
from ..services import primer_registry_service

router = APIRouter(prefix="/api/primer-registry", tags=["primer-registry"])


@router.get("/search", response_model=List[PrimerRegistryEntryOut])
def search(q: str = "", limit: int = 25):
    try:
        return primer_registry_service.search_primers(q, limit)
    except requests.RequestException as e:
        raise HTTPException(502, f"Could not reach the Google Sheet: {e}")
    except ValueError as e:
        raise HTTPException(400, str(e))
