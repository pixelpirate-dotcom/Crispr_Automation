from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import CassetteBuildIn, CassetteBuildOut, CassetteOut
from ..services import cassette_service

router = APIRouter(prefix="/api/runs/{run_id}/cassette", tags=["cassette"])

# Cas9 guides are 20nt (SpCas9 tracrRNA scaffold design); Cpf1 guides are
# 23nt (PRISM-2 direct-repeat design) — see build_grna_cassette() /
# build_cpf1_grna_cassette() in cassette_service.py.
GUIDE_LENGTH = {"Cas9": 20, "Cpf1": 23}


def _build_one(nuclease_family: str, grna: str, pam: str, rank):
    grna = grna.upper().strip()
    expected_len = GUIDE_LENGTH[nuclease_family]
    if len(grna) != expected_len:
        return None

    if nuclease_family == "Cas9":
        cassette, rc6 = cassette_service.build_grna_cassette(grna)
        return CassetteOut(
            rank=rank, grna=grna, pam=pam.upper(),
            cassette_length=len(cassette), cassette_sequence=cassette,
            htx1=cassette_service.HTX1, protospacer=grna, hdv_ribozyme=cassette_service.HDV,
            rc_6bp=rc6, hh_ribozyme=cassette_service.HH_FIXED, scaffold=cassette_service.SCAFFOLD,
        )

    cassette = cassette_service.build_cpf1_grna_cassette(grna)
    return CassetteOut(
        rank=rank, grna=grna, pam=pam.upper(),
        cassette_length=len(cassette), cassette_sequence=cassette,
        htx1=cassette_service.HTX1, protospacer=grna, hdv_ribozyme=cassette_service.HDV,
        direct_repeat=cassette_service.CPF1_DIRECT_REPEAT,
    )


@router.post("", response_model=CassetteBuildOut)
def build_cassette(run_id: str, payload: CassetteBuildIn):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    expected_len = GUIDE_LENGTH[run.nuclease_family]

    # Building directly from a raw guide sequence (e.g. a CCTop-only pick from
    # the Filter & Rank table that has no CHOPCHOP rank to look up).
    if payload.sequence:
        result = _build_one(run.nuclease_family, payload.sequence, payload.pam or "", None)
        if result is None:
            raise HTTPException(400, f"Guide must be exactly {expected_len}bp for {run.nuclease_family}, got {len(payload.sequence.strip())}")
        run.cassette_result = result.model_dump()
        return CassetteBuildOut(run_id=run_id, cassettes=[result])

    if run.chopchop_df is None or run.chopchop_df.empty:
        raise HTTPException(400, "Run CHOPCHOP first for this run_id")

    ranks = payload.ranks or "1"
    df = run.chopchop_df
    if ranks.strip().lower() == "all":
        selected = df
    else:
        try:
            rank_list = [int(r.strip()) for r in ranks.split(",")]
        except ValueError:
            raise HTTPException(400, "ranks must be comma-separated integers or 'all'")
        selected = df[df["Rank"].isin(rank_list)]

    if selected.empty:
        raise HTTPException(404, "No guides matched the selected ranks")

    cassettes = []
    for _, row in selected.iterrows():
        grna = str(row.get("gRNA (20-mer)", ""))
        result = _build_one(run.nuclease_family, grna, str(row.get("PAM", "")), int(row["Rank"]))
        if result is not None:
            cassettes.append(result)

    if not cassettes:
        raise HTTPException(400, f"No {expected_len}nt guides among the selected ranks")

    if len(cassettes) == 1:
        run.cassette_result = cassettes[0].model_dump()

    return CassetteBuildOut(run_id=run_id, cassettes=cassettes)
