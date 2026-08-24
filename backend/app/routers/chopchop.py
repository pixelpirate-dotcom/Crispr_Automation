from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import ChopchopRunOut
from ..services import chopchop_service

router = APIRouter(prefix="/api/runs/{run_id}/chopchop", tags=["chopchop"])


@router.post("", response_model=ChopchopRunOut)
def run_chopchop(run_id: str):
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

    df = chopchop_service.parse_chopchop_output(tsv_path, pam_length=len(run.pam), pam_position=run.pam_position)

    run.chopchop_df = df
    run.chopchop_scoring_used = scoring_used
    store.save(run)

    guides = chopchop_service.guide_dicts(df)
    return ChopchopRunOut(
        run_id=run_id,
        scoring_used=scoring_used,
        total_guides=len(guides),
        guides=guides,
        warning=warning,
    )
