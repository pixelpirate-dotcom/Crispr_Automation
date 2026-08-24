from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import AnalyzeIn, AnalyzeOut
from ..services import analysis_service, cctop_service, chopchop_service

router = APIRouter(prefix="/api/runs/{run_id}/analyze", tags=["analyze"])


@router.post("", response_model=AnalyzeOut)
def analyze(run_id: str, payload: AnalyzeIn):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    try:
        tsv_path, scoring_used, warning = chopchop_service.run_chopchop(
            run.run_dir, f"{run.run_dir}/query.fa", run.target_type, run.nuclease_t_flag,
            run.pam, run.target_size, run.scoring_method,
        )
    except RuntimeError as e:
        raise HTTPException(500, str(e))

    chopchop_df = chopchop_service.parse_chopchop_output(
        tsv_path, pam_length=len(run.pam), pam_position=run.pam_position,
    )
    run.chopchop_df = chopchop_df
    run.chopchop_scoring_used = scoring_used

    try:
        cctop_targets = cctop_service.scan_sequence_for_targets(
            run.seq_clean, run.run_dir, run.cctop_pam, run.target_size,
            payload.total_mm, payload.core_length, payload.core_mm,
            payload.five_prime_limitation, payload.three_prime_limitation, run.pam_position,
        )
    except RuntimeError as e:
        raise HTTPException(500, f"CCTop scan failed: {e}")

    store.save(run)

    merged = analysis_service.merge_results(chopchop_df, cctop_targets)

    both = sum(1 for g in merged if g["found_by"] == "both")
    chopchop_only = sum(1 for g in merged if g["found_by"] == "chopchop_only")
    cctop_only = sum(1 for g in merged if g["found_by"] == "cctop_only")

    return AnalyzeOut(
        run_id=run_id,
        scoring_used=scoring_used,
        total_guides=len(merged),
        both_tools_count=both,
        chopchop_only_count=chopchop_only,
        cctop_only_count=cctop_only,
        cctop_pam_used=run.cctop_pam,
        cctop_pam_exact=run.cctop_pam_exact,
        guides=merged,
        warning=warning,
    )
