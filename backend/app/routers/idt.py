from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import IdtAnalyzeIn, IdtAnalyzeOut, IdtPrimerResult
from ..services import idt_service

router = APIRouter(prefix="/api/runs/{run_id}/idt", tags=["idt"])


@router.post("", response_model=IdtAnalyzeOut)
def analyze_idt(run_id: str, payload: IdtAnalyzeIn):
    try:
        store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    try:
        result = idt_service.analyze_primer_pair(payload.primer1, payload.primer2)
    except KeyError as e:
        raise HTTPException(500, f"IDT API credentials not configured: missing {e}")
    except Exception as e:
        raise HTTPException(502, f"IDT API call failed: {e}")

    return IdtAnalyzeOut(
        primer1=IdtPrimerResult(**result["primer1"]),
        primer2=IdtPrimerResult(**result["primer2"]),
        hetero_dimer_dg=result["hetero_dimer_dg"],
        hetero_dimer_bp=result["hetero_dimer_bp"],
    )
